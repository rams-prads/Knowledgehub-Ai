from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.database import SessionLocal
from app.models.document import Document
from app.services.storage_service import StorageService
from app.services.chunking_service import ChunkingService
from app.services.parser_service import ParserService
from app.services.embedding_service import EmbeddingService
from app.services.chunk_service import ChunkService


class DocumentService:
    def __init__(self):
        self.storage = StorageService()
        self.parser = ParserService()
        self.chunker = ChunkingService()
        self.chunk_service = ChunkService()
        self.embedding = EmbeddingService()

    def register_uploads(
        self,
        files: list[UploadFile],
        db: Session,
    ) -> list[Document]:
        """Persist files and document rows only — the heavy work
        (parsing, chunking, embedding) runs as a background task."""

        documents = []

        for file in files:

            stored_file = self.storage.save_file(file)

            document = Document(
                id=f"doc_{uuid4().hex}",
                original_filename=stored_file["original_filename"],
                stored_filename=stored_file["stored_filename"],
                file_path=stored_file["path"],
                status="processing",
            )

            db.add(document)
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

        try:
            pages = self.parser.extract_pages(file_path)

            chunks = self.chunker.chunk_pages(pages)

            if not chunks:
                raise ValueError(
                    "No text could be extracted from the document"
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
