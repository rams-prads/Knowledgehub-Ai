import time
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.database import SessionLocal
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.document_file import DocumentFile
from app.services.chunk_service import ChunkService
from app.services.chunking_service import ChunkingService
from app.services.embedding_service import EmbeddingService
from app.services.parser_service import ParserService
from app.services.storage_service import StorageService


def passage_text(chunk) -> str:
    """What gets embedded: the section title, then the text."""

    title = chunk.section_title

    if title and not chunk.text.startswith(title):
        return f"{title}\n{chunk.text}"

    return chunk.text


class DocumentService:
    def __init__(self):
        self.storage = StorageService()
        self.chunker = ChunkingService()
        self.chunk_service = ChunkService()
        self.embedding = EmbeddingService()

    def register_uploads(
        self,
        files: list[UploadFile],
        db: Session,
    ) -> list[Document]:
        """Persist files and document rows only — the heavy work
        (parsing, chunking, embedding) runs as a background task.

        A file identical to one already indexed (same sha256) is not stored
        twice: the existing document is returned instead, so the dean never
        gets duplicate citations from two copies of the same rule book."""

        documents = []

        for file in files:

            stored_file = self.storage.save_file(file)

            existing = (
                db.query(Document)
                .filter(
                    Document.content_hash == stored_file["content_hash"],
                    Document.status != "failed",
                )
                .first()
            )

            if existing is not None:
                self.storage.delete_file(stored_file["path"])
                existing.duplicate = True
                documents.append(existing)
                continue

            document = Document(
                id=f"doc_{uuid4().hex}",
                original_filename=stored_file["original_filename"],
                stored_filename=stored_file["stored_filename"],
                file_path=stored_file["path"],
                content_hash=stored_file["content_hash"],
                file_size=stored_file["file_size"],
                file_type=stored_file["file_type"],
                status="processing",
            )

            db.add(document)

            if settings.STORE_FILES_IN_DB:
                db.flush()
                db.add(DocumentFile(
                    document_id=document.id,
                    data=Path(stored_file["path"]).read_bytes(),
                ))

            documents.append(document)

        db.commit()

        for document in documents:
            db.refresh(document)

        return documents

    def process_document(
        self,
        document_id: str,
        file_path: str,
        resume: bool = False,
        time_budget: float | None = None,
    ) -> bool:
        """Parse, chunk and embed a document. Opens its own session (the
        request session may be closed by the time this runs).

        With a time budget (serverless hosts stop a request after a few
        minutes) it stops between embedding batches once the budget is
        spent and leaves the document "processing"; calling it again with
        resume=True embeds only the chunks still missing. Returns True when
        the document is finished (ready or failed)."""

        db = SessionLocal()
        started = time.monotonic()

        try:
            existing = (
                db.query(Chunk.id).filter(Chunk.document_id == document_id).limit(1).first()
            )

            if not (resume and existing):
                # A fresh index (or re-index) starts from a clean slate.
                db.query(Chunk).filter(Chunk.document_id == document_id).delete()
                db.commit()

                parser = ParserService()
                pages = parser.extract(file_path)
                chunks = self.chunker.chunk_pages(pages)

                if not chunks:
                    raise ValueError(
                        "No text could be read from this document. It looks like a scan "
                        "(pictures of pages); reading scans needs OCR, which is off on this server."
                    )

                self.chunk_service.create_chunks(
                    document_id=document_id,
                    chunks=chunks,
                    db=db,
                )

                # Recorded now, so a resumed run does not need to parse again.
                document = db.get(Document, document_id)
                document.page_count = (
                    sum(1 for page in pages if page.get("page_index") is not None)
                    or sum(1 for page in pages if page.get("page_number") is not None)
                    or None
                )
                document.warnings = "\n".join(parser.warnings) or None
                db.commit()

            pending = (
                db.query(Chunk)
                .filter(Chunk.document_id == document_id, Chunk.embedding.is_(None))
                .order_by(Chunk.chunk_index)
                .all()
            )

            # Embed in batches, committing per batch so a partially
            # embedded document is already queryable (retrieval filters
            # on embedding IS NOT NULL) and a stopped run loses nothing.
            batch_size = settings.EMBED_BATCH_SIZE

            for start in range(0, len(pending), batch_size):

                # Every run embeds at least one batch, so it always moves on.
                if start > 0 and time_budget is not None and time.monotonic() - started > time_budget:
                    return False

                batch = pending[start:start + batch_size]

                # The heading travels with the text, so "9. Attendance"
                # under Ordinance 10 is found by a question that names
                # Ordinance 10 or annual-system examinations.
                embeddings = self.embedding.embed_passages(
                    [passage_text(chunk) for chunk in batch]
                )

                for chunk, embedding in zip(batch, embeddings):
                    chunk.embedding = embedding

                db.commit()

            document = db.get(Document, document_id)
            document.status = "ready"
            document.error_message = None
            db.commit()
            return True

        except Exception as error:

            db.rollback()

            document = db.get(Document, document_id)

            if document is not None:
                document.status = "failed"
                document.error_message = str(error)[:2000]
                db.commit()

            return True

        finally:
            db.close()

    def mark_for_reindex(self, document: Document, db: Session) -> None:

        document.status = "processing"
        document.error_message = None
        document.warnings = None
        db.commit()

    def local_file(self, document: Document, db: Session) -> Path | None:
        """The original file on disk, restored from the database copy when
        the disk was wiped (a restart on a free host). None if it is gone."""

        path = Path(document.file_path)

        if path.is_file():
            return path

        saved = db.get(DocumentFile, document.id)

        if saved is None:
            return None

        restored = self.storage.upload_dir / document.stored_filename
        restored.parent.mkdir(parents=True, exist_ok=True)
        restored.write_bytes(saved.data)

        if document.file_path != str(restored):
            document.file_path = str(restored)
            db.commit()

        return restored

    def delete_document(self, document: Document, db: Session) -> None:
        """Remove the document, its chunks and its file."""

        file_path = document.file_path

        db.delete(document)
        db.commit()

        self.storage.delete_file(file_path)
