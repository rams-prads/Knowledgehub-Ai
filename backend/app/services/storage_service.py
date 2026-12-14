import hashlib
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile

from app.core.config import settings
from app.services.parser_service import SUPPORTED_EXTENSIONS

COPY_BLOCK = 1024 * 1024


class StorageService:

    @property
    def upload_dir(self) -> Path:
        # Read on every use, so a changed UPLOAD_DIR (tests, tools) applies.
        path = Path(settings.UPLOAD_DIR)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_file(self, file: UploadFile) -> dict:
        """Save an upload under a random name, hashing it on the way so
        duplicate uploads can be recognised. Rejects unsupported types and
        files over MAX_UPLOAD_MB."""

        original = Path(file.filename or "upload").name
        extension = Path(original).suffix.lower()

        if extension not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=415,
                detail=f"{original}: unsupported file type. Upload PDF, Word (.docx), TXT or Markdown.",
            )

        stored_filename = f"{uuid4()}{extension}"
        file_path = self.upload_dir / stored_filename

        limit = settings.MAX_UPLOAD_MB * 1024 * 1024
        digest = hashlib.sha256()
        size = 0

        try:
            with file_path.open("wb") as buffer:

                while block := file.file.read(COPY_BLOCK):

                    size += len(block)

                    if size > limit:
                        raise HTTPException(
                            status_code=413,
                            detail=f"{original} is larger than {settings.MAX_UPLOAD_MB} MB.",
                        )

                    digest.update(block)
                    buffer.write(block)

        except HTTPException:
            file_path.unlink(missing_ok=True)
            raise

        return {
            "original_filename": original,
            "stored_filename": stored_filename,
            "path": str(file_path),
            "content_hash": digest.hexdigest(),
            "file_size": size,
            "file_type": extension.lstrip("."),
        }

    def delete_file(self, path: str) -> None:

        Path(path).unlink(missing_ok=True)
