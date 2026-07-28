from pathlib import Path
from uuid import uuid4
import shutil

from fastapi import UploadFile


class StorageService:
    def __init__(self):
        self.upload_dir = Path("uploads")
        self.upload_dir.mkdir(exist_ok=True)

    def save_file(self, file: UploadFile) -> dict:
        """
        Save an uploaded file and return metadata.
        """

        extension = Path(file.filename).suffix

        stored_filename = f"{uuid4()}{extension}"

        file_path = self.upload_dir / stored_filename

        with file_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        return {
            "original_filename": file.filename,
            "stored_filename": stored_filename,
            "path": str(file_path),
        }