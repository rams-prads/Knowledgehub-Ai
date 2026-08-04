from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.schemas.document import DocumentResponse
from app.services.document_service import DocumentService

router = APIRouter(prefix="/documents", tags=["Documents"])

document_service = DocumentService()


@router.post("/upload", response_model=list[DocumentResponse])
def upload_documents(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    return document_service.upload_documents(files, db)
