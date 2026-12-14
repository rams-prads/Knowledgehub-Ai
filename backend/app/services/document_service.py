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
    ) -> None:
        """Background ingestion. Opens its own session — the request
        session is closed by the time this runs."""

        db = SessionLocal()
        parser = ParserService()

        try:
            # Re-indexing starts from a clean slate.
            db.query(Chunk).filter(Chunk.document_id == document_id).delete()
            db.commit()

            pages = parser.extract(file_path)

            chunks = self.chunker.chunk_pages(pages)

            if not chunks:
                raise ValueError(
                    "No text could be extracted from the document. If it is a scan, "
                    "install Tesseract OCR and re-index it."
                )

            chunk_records = self.chunk_service.create_chunks(
                document_id=document_id,
                chunks=chunks,
                db=db,
            )

            # Embed in batches, committing per batch so a partially
            # embedded document is already queryable (retrieval filters
            # on embedding IS NOT NULL).
            batch_size = settings.EMBED_BATCH_SIZE

            for start in range(0, len(chunk_records), batch_size):

                batch = chunk_records[start:start + batch_size]

                embeddings = self.embedding.embed_passages(
                    [chunk.text for chunk in batch]
                )

                for chunk, embedding in zip(batch, embeddings):
                    chunk.embedding = embedding

                db.commit()

            document = db.get(Document, document_id)
            document.status = "ready"
            document.error_message = None
            document.page_count = sum(1 for page in pages if page.get("page_index") is not None) or None
            document.warnings = "\n".join(parser.warnings) or None
            db.commit()

        except Exception as error:

            db.rollback()

            document = db.get(Document, document_id)

            if document is not None:
                document.status = "failed"
                document.error_message = str(error)[:2000]
                db.commit()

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
