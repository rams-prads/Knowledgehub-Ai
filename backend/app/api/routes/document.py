from fastapi import APIRouter, UploadFile, File

from app.services.document_service import DocumentService

router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)

document_service = DocumentService()


@router.post("/upload")
def upload_document(
    file: UploadFile = File(...)
):
    return document_service.upload_document(file)