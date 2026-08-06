from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.models.document import Document
from app.schemas.document import DocumentResponse
from app.services.document_service import DocumentService

router = APIRouter(prefix="/documents", tags=["Documents"])

document_service = DocumentService()


@router.post("/upload", response_model=list[DocumentResponse])
def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    documents = document_service.register_uploads(files, db)

    for document in documents:
        background_tasks.add_task(
            document_service.process_document,
            document.id,
            document.file_path,
        )

    return documents


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    db: Session = Depends(get_db),
):
    return (
        db.query(Document)
        .order_by(Document.uploaded_at.desc())
        .all()
    )
