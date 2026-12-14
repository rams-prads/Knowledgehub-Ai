import mimetypes

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.database.database import get_db
from app.models.chunk import Chunk
from app.models.document import Document
from app.schemas.document import ChunkResponse, DocumentRename, DocumentResponse, OutlineEntry
from app.services.document_service import DocumentService

router = APIRouter(prefix="/documents", tags=["Documents"])

document_service = DocumentService()


def get_document_or_404(document_id: str, db: Session) -> Document:

    document = db.get(Document, document_id)

    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")

    return document


def with_chunk_counts(documents: list[Document], db: Session) -> list[Document]:

    counts = dict(
        db.query(Chunk.document_id, func.count(Chunk.id))
        .filter(Chunk.document_id.in_([d.id for d in documents]))
        .group_by(Chunk.document_id)
        .all()
    ) if documents else {}

    for document in documents:
        document.chunk_count = counts.get(document.id, 0)

    return documents


@router.post("/upload", response_model=list[DocumentResponse], dependencies=[Depends(require_admin)])
def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    documents = document_service.register_uploads(files, db)

    for document in documents:

        if not getattr(document, "duplicate", False):
            background_tasks.add_task(
                document_service.process_document,
                document.id,
                document.file_path,
            )

    return with_chunk_counts(documents, db)


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    db: Session = Depends(get_db),
):
    documents = (
        db.query(Document)
        .order_by(Document.uploaded_at.desc())
        .all()
    )

    return with_chunk_counts(documents, db)


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(document_id: str, db: Session = Depends(get_db)):

    return with_chunk_counts([get_document_or_404(document_id, db)], db)[0]


@router.get("/{document_id}/file")
def get_document_file(document_id: str, db: Session = Depends(get_db)):
    """The original file, served inline so the browser's own PDF viewer
    can open it at a page (…/file#page=12)."""

    document = get_document_or_404(document_id, db)
    path = document_service.local_file(document, db)

    if path is None:
        raise HTTPException(status_code=404, detail="The original file is missing from the server")

    media_type = mimetypes.guess_type(document.original_filename)[0] or "application/octet-stream"

    return FileResponse(
        path,
        media_type=media_type,
        filename=document.original_filename,
        content_disposition_type="inline",
    )


@router.get("/{document_id}/outline", response_model=list[OutlineEntry])
def get_document_outline(document_id: str, db: Session = Depends(get_db)):
    """Every section heading in reading order, with its first page."""

    get_document_or_404(document_id, db)

    rows = (
        db.query(Chunk.section_title, Chunk.page_start, Chunk.page_index, Chunk.chunk_index)
        .filter(Chunk.document_id == document_id)
        .order_by(Chunk.chunk_index)
        .all()
    )

    outline = []
    previous = None

    for title, page_start, page_index, chunk_index in rows:

        if title and title != previous:
            outline.append(
                OutlineEntry(
                    section_title=title,
                    page_start=page_start,
                    page_index=page_index,
                    chunk_index=chunk_index,
                )
            )

        previous = title

    return outline


@router.get("/{document_id}/chunks", response_model=list[ChunkResponse])
def get_document_chunks(
    document_id: str,
    start: int = Query(0, ge=0),
    limit: int = Query(5, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """A window of chunks in reading order (used by the passage viewer)."""

    get_document_or_404(document_id, db)

    return (
        db.query(Chunk)
        .filter(Chunk.document_id == document_id, Chunk.chunk_index >= start)
        .order_by(Chunk.chunk_index)
        .limit(limit)
        .all()
    )


@router.patch("/{document_id}", response_model=DocumentResponse, dependencies=[Depends(require_admin)])
def rename_document(document_id: str, body: DocumentRename, db: Session = Depends(get_db)):

    document = get_document_or_404(document_id, db)
    document.original_filename = body.original_filename.strip()
    db.commit()
    db.refresh(document)

    return with_chunk_counts([document], db)[0]


@router.post("/{document_id}/reindex", response_model=DocumentResponse, dependencies=[Depends(require_admin)])
def reindex_document(
    document_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Parse, chunk and embed the stored file again (after a parser or
    model upgrade, or once OCR is installed)."""

    document = get_document_or_404(document_id, db)

    if document.status == "processing":
        raise HTTPException(status_code=409, detail="This document is already being indexed")

    if document_service.local_file(document, db) is None:
        raise HTTPException(status_code=410, detail="The original file is missing; upload it again")

    document_service.mark_for_reindex(document, db)
    background_tasks.add_task(document_service.process_document, document.id, document.file_path)
    db.refresh(document)

    return with_chunk_counts([document], db)[0]


@router.delete("/{document_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_document(document_id: str, db: Session = Depends(get_db)):

    document = get_document_or_404(document_id, db)

    if document.status == "processing":
        raise HTTPException(status_code=409, detail="Wait for indexing to finish before deleting")

    document_service.delete_document(document, db)
