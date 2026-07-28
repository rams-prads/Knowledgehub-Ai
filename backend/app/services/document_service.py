from fastapi import UploadFile

from app.services.storage_service import StorageService


class DocumentService:
    def __init__(self):
        self.storage = StorageService()

    def upload_document(self, file: UploadFile):
        """
        Process a document upload.
        """

        stored_file = self.storage.save_file(file)

        return {
            "status": "uploaded",
            "document": stored_file,
        }