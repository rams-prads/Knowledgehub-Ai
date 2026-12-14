import io
import mimetypes
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import settings
from app.database.database import get_db
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.page_text import PageText
from app.models.upload_part import UploadPart
from app.schemas.document import ChunkResponse, DocumentRename, DocumentResponse, OutlineEntry, UploadComplete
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

    processing = [d.id for d in documents if d.status == "processing"]

    indexed = dict(
        db.query(Chunk.document_id, func.count(Chunk.id))
        .filter(Chunk.document_id.in_(processing), Chunk.embedding.isnot(None))
        .group_by(Chunk.document_id)
        .all()
    ) if processing else {}

    for document in documents:
        document.chunk_count = counts.get(document.id, 0)
        # How far indexing has got, for the progress line in the library.
        document.indexed_count = (
            indexed.get(document.id, 0) if document.status == "processing" else document.chunk_count
        )

    return documents


def schedule_processing(
    documents: list[Document],
    background_tasks: BackgroundTasks,
    db: Session,
) -> None:
    """Index new documents after the response (a normal server), or
    before it (PROCESS_INLINE, for serverless hosts that stop work once
    the response is sent)."""

    for document in documents:

        if getattr(document, "duplicate", False):
            continue

        if settings.PROCESS_INLINE:
            # Stops after the time budget; the browser then calls /continue.
            document_service.process_document(
                document.id,
                document.file_path,
                time_budget=settings.INDEX_TIME_BUDGET_SECONDS,
            )
        else:
            background_tasks.add_task(
                document_service.process_document,
                document.id,
                document.file_path,
            )

    if settings.PROCESS_INLINE:
        # process_document used its own session; read its results.
        db.expire_all()


@router.post("/upload", response_model=list[DocumentResponse], dependencies=[Depends(require_admin)])
def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    documents = document_service.register_uploads(files, db)
    duplicates = {d.id for d in documents if getattr(d, "duplicate", False)}

    schedule_processing(documents, background_tasks, db)

    for document in documents:
        document.duplicate = document.id in duplicates

    return with_chunk_counts(documents, db)


# A request that has not touched the document for this long has ended
# (Vercel stops a request after 300 s; one OCR page takes well under 90 s).
HEARTBEAT_SECONDS = 100

UPLOAD_ID = re.compile(r"^[a-f0-9]{32}$")
MAX_PARTS = 200


def check_upload_id(upload_id: str) -> None:

    if not UPLOAD_ID.match(upload_id):
        raise HTTPException(status_code=400, detail="Invalid upload id")


@router.put("/uploads/{upload_id}/parts/{part_index}", status_code=204, dependencies=[Depends(require_admin)])
async def upload_part(
    upload_id: str,
    part_index: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """One piece of a large file (see UploadPart). The browser sends the
    pieces in order, then calls /complete."""

    check_upload_id(upload_id)

    if not 0 <= part_index < MAX_PARTS:
        raise HTTPException(status_code=400, detail="Too many parts")

    data = await request.body()

    if not data:
        raise HTTPException(status_code=400, detail="Empty part")

    if len(data) > (settings.UPLOAD_PART_MB + 0.5) * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Part too large")

    db.merge(UploadPart(upload_id=upload_id, part_index=part_index, data=data))
    db.commit()


@router.post("/uploads/{upload_id}/complete", response_model=list[DocumentResponse], dependencies=[Depends(require_admin)])
def complete_upload(
    upload_id: str,
    body: UploadComplete,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Put a file sent in parts back together and handle it like a normal
    upload."""

    check_upload_id(upload_id)

    parts = (
        db.query(UploadPart)
        .filter(UploadPart.upload_id == upload_id)
        .order_by(UploadPart.part_index)
        .all()
    )

    if [part.part_index for part in parts] != list(range(body.parts)):
        raise HTTPException(status_code=400, detail="Some parts of the file did not arrive. Upload it again.")

    data = b"".join(part.data for part in parts)

    db.query(UploadPart).filter(UploadPart.upload_id == upload_id).delete()

    # Pieces of uploads that were never finished.
    db.query(UploadPart).filter(UploadPart.created_at < datetime.utcnow() - timedelta(days=1)).delete()
    db.commit()

    upload = UploadFile(file=io.BytesIO(data), filename=body.filename)

    return upload_documents(background_tasks, [upload], db)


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


@router.get("/{document_id}/ocr-pages", dependencies=[Depends(require_admin)])
def ocr_pages(document_id: str, db: Session = Depends(get_db)):
    """The text OCR read from each scanned page, with how sure it was
    (for an admin to check a scan, page by page)."""

    get_document_or_404(document_id, db)
    rows = (
        db.query(PageText)
        .filter(PageText.document_id == document_id)
        .order_by(PageText.page_index)
        .all()
    )
    return [
        {
            "page": row.page_index,
            "engine": row.engine,
            "model": row.model,
            "agreement": row.agreement,
            "note": row.note,
            "text": row.text,
        }
        for row in rows
    ]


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

    # On a serverless host nothing indexes in the background, so a
    # "processing" document is one that a stopped request left half done
    # and may be started over. Elsewhere a worker may still be on it.
    if document.status == "processing" and not settings.PROCESS_INLINE:
        raise HTTPException(status_code=409, detail="This document is already being indexed")

    if document_service.local_file(document, db) is None:
        raise HTTPException(status_code=410, detail="The original file is missing; upload it again")

    document_service.mark_for_reindex(document, db)
    schedule_processing([document], background_tasks, db)
    db.refresh(document)

    return with_chunk_counts([document], db)[0]


@router.post("/{document_id}/continue", response_model=DocumentResponse, dependencies=[Depends(require_admin)])
def continue_indexing(document_id: str, db: Session = Depends(get_db)):
    """Carry on indexing a large document that one request could not finish
    in time. The browser calls this until the document is ready."""

    document = get_document_or_404(document_id, db)

    if document.status == "processing":

        now = datetime.utcnow()

        if document.heartbeat_at is not None:
            # Another request is working on it right now (it touches
            # heartbeat_at after every page or batch).
            if document.heartbeat_at > now - timedelta(seconds=HEARTBEAT_SECONDS):
                document.busy = True
                return with_chunk_counts([document], db)[0]
        elif document.scanned_pages is None:
            # Not started yet, or started before heartbeat_at existed.
            has_chunks = db.query(Chunk.id).filter(Chunk.document_id == document.id).limit(1).first()
            recent = document.uploaded_at and document.uploaded_at > now - timedelta(minutes=10)

            if not has_chunks and recent:
                # The upload request is probably still reading the file.
                document.busy = True
                return with_chunk_counts([document], db)[0]

        if document_service.local_file(document, db) is None:
            raise HTTPException(status_code=410, detail="The original file is missing; upload it again")

        document_service.process_document(
            document.id,
            document.file_path,
            resume=True,
            time_budget=settings.INDEX_TIME_BUDGET_SECONDS if settings.PROCESS_INLINE else None,
        )
        db.expire_all()
        db.refresh(document)

    return with_chunk_counts([document], db)[0]


@router.delete("/{document_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_document(document_id: str, db: Session = Depends(get_db)):

    document = get_document_or_404(document_id, db)

    if document.status == "processing" and not settings.PROCESS_INLINE:
        raise HTTPException(status_code=409, detail="Wait for indexing to finish before deleting")

    document_service.delete_document(document, db)
