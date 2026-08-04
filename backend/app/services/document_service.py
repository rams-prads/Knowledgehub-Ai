from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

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
        self.chunker= ChunkingService()
        self.chunk_service = ChunkService()
        self.embedding = EmbeddingService()

    def upload_documents(
        self,
        files: list[UploadFile],
        db: Session,
    ):
        return [
            self.upload_document(file, db)
            for file in files
        ]

    def upload_document(
        self,
        file: UploadFile,
        db: Session,
    ):
        # Save uploaded file
        stored_file = self.storage.save_file(file)

        # Create document record
        document = Document(
            id=f"doc_{uuid4().hex}",
            original_filename=stored_file["original_filename"],
            stored_filename=stored_file["stored_filename"],
            file_path=stored_file["path"],
            status="uploaded",
        )

        # Save document
        db.add(document)
        db.commit()
        db.refresh(document)

        # Extract text from PDF
        text = self.parser.extract_text(document.file_path)

        # Split text into chunks
        chunks = self.chunker.chunk_text(text)

        # Save chunks
        chunk_records = self.chunk_service.create_chunks(
            document_id=document.id,
            chunks=chunks,
            db=db,
        )

        for chunk in chunk_records:

            chunk.embedding = self.embedding.generate_embedding(
                chunk.text
            )

        db.commit()

        return document