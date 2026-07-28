from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.models.document import Document
from app.services.storage_service import StorageService
from app.services.chunking_service import ChunkingService
from app.services.parser_service import ParserService
from app.services.embedding_service import EmbeddingService


class DocumentService:
    def __init__(self):
        self.storage = StorageService()
        self.parser = ParserService()
        self.chunker= ChunkingService()
        self.embedding = EmbeddingService()

    def upload_document(self,file: UploadFile, db: Session,):
        # Save the uploaded file
        stored_file = self.storage.save_file(file)

        # Create a new database record
        document = Document(
            id=f"doc_{uuid4().hex}",
            original_filename=stored_file["original_filename"],
            stored_filename=stored_file["stored_filename"],
            file_path=stored_file["path"],
            status="uploaded",
        )

        # Save the record to the database
        db.add(document)
        db.commit()
        db.refresh(document)

        text = self.parser.extract_text(document.file_path)

        chunks = self.chunker.chunk_text(text)

        print("\nGenerated Chunks:\n")

        for chunk in chunks:
            print(chunk)

        return document