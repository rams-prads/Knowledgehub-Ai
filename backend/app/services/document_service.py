import logging
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.database import SessionLocal
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.document_file import DocumentFile
from app.models.page_text import PageText
from app.services.chunk_service import ChunkService
from app.services.chunking_service import ChunkingService
from app.services.embedding_service import EmbeddingService
from app.services.ocr_service import ENGINE_TESSERACT, OcrService
from app.services.parser_service import ParserService
from app.services.storage_service import StorageService

logger = logging.getLogger(__name__)

# Leave this much of a request's time budget for the pages still being read
# when it runs out (a Gemini call can take a while).
OCR_TAIL_SECONDS = 60


def passage_text(chunk) -> str:
    """What gets embedded: the section title, then the text."""

    title = chunk.section_title

    if title and not chunk.text.startswith(title):
        return f"{title}\n{chunk.text}"

    return chunk.text


class DocumentService:
    def __init__(self):
        self.storage = StorageService()
        self.chunker = ChunkingService()
        self.chunk_service = ChunkService()
        self.embedding = EmbeddingService()

    def register_uploads(
        self,
        files: list[UploadFile],
        db: Session,
    ) -> list[Document]:
        """Persist files and document rows only — the heavy work
        (parsing, chunking, embedding) runs as a background task.

        A file identical to one already indexed (same sha256) is not stored
        twice: the existing document is returned instead, so the dean never
        gets duplicate citations from two copies of the same rule book."""

        documents = []

        for file in files:

            stored_file = self.storage.save_file(file)

            existing = (
                db.query(Document)
                .filter(
                    Document.content_hash == stored_file["content_hash"],
                    Document.status != "failed",
                )
                .first()
            )

            if existing is not None:
                self.storage.delete_file(stored_file["path"])
                existing.duplicate = True
                documents.append(existing)
                continue

            document = Document(
                id=f"doc_{uuid4().hex}",
                original_filename=stored_file["original_filename"],
                stored_filename=stored_file["stored_filename"],
                file_path=stored_file["path"],
                content_hash=stored_file["content_hash"],
                file_size=stored_file["file_size"],
                file_type=stored_file["file_type"],
                status="processing",
            )

            db.add(document)

            if settings.STORE_FILES_IN_DB:
                db.flush()
                db.add(DocumentFile(
                    document_id=document.id,
                    data=Path(stored_file["path"]).read_bytes(),
                ))

            documents.append(document)

        db.commit()

        for document in documents:
            db.refresh(document)

        return documents

    def process_document(
        self,
        document_id: str,
        file_path: str,
        resume: bool = False,
        time_budget: float | None = None,
    ) -> bool:
        """Parse, chunk and embed a document. Opens its own session (the
        request session may be closed by the time this runs).

        With a time budget (serverless hosts stop a request after a few
        minutes) it stops between embedding batches once the budget is
        spent and leaves the document "processing"; calling it again with
        resume=True embeds only the chunks still missing. Returns True when
        the document is finished (ready or failed)."""

        db = SessionLocal()
        started = time.monotonic()

        try:
            existing = (
                db.query(Chunk.id).filter(Chunk.document_id == document_id).limit(1).first()
            )

            if not (resume and existing):
                # A fresh index (or re-index) starts from a clean slate.
                db.query(Chunk).filter(Chunk.document_id == document_id).delete()
                db.commit()

                self._heartbeat(db, document_id)

                parser = ParserService()

                if Path(file_path).suffix.lower() == ".pdf":
                    # Scanned pages are read first, over as many requests
                    # as it takes; every page is saved as soon as it is read.
                    if not self.read_scanned_pages(db, document_id, file_path, started, time_budget):
                        self._heartbeat(db, document_id, clear=True)
                        return False

                    saved = (
                        db.query(PageText).filter(PageText.document_id == document_id).all()
                        if OcrService.enabled() else []
                    )
                    pages = parser.extract_pages(
                        file_path,
                        ocr_texts={row.page_index: row.text for row in saved},
                        ocr_notes={row.page_index: row.note for row in saved if row.note},
                    )
                else:
                    pages = parser.extract(file_path)

                chunks = self.chunker.chunk_pages(pages)

                if not chunks:
                    raise ValueError(
                        "No text could be read from this document. It looks like a scan "
                        "(pictures of pages) that OCR could not read. Re-index it to try again."
                    )

                self.chunk_service.create_chunks(
                    document_id=document_id,
                    chunks=chunks,
                    db=db,
                )

                # Recorded now, so a resumed run does not need to parse again.
                document = db.get(Document, document_id)
                document.page_count = (
                    sum(1 for page in pages if page.get("page_index") is not None)
                    or sum(1 for page in pages if page.get("page_number") is not None)
                    or None
                )
                document.warnings = "\n".join(parser.warnings) or None
                db.commit()

            pending = (
                db.query(Chunk)
                .filter(Chunk.document_id == document_id, Chunk.embedding.is_(None))
                .order_by(Chunk.chunk_index)
                .all()
            )

            # Embed in batches, committing per batch so a partially
            # embedded document is already queryable (retrieval filters
            # on embedding IS NOT NULL) and a stopped run loses nothing.
            batch_size = settings.EMBED_BATCH_SIZE

            for start in range(0, len(pending), batch_size):

                # Every run embeds at least one batch, so it always moves on.
                if start > 0 and time_budget is not None and time.monotonic() - started > time_budget:
                    self._heartbeat(db, document_id, clear=True)
                    return False

                batch = pending[start:start + batch_size]

                # The heading travels with the text, so "9. Attendance"
                # under Ordinance 10 is found by a question that names
                # Ordinance 10 or annual-system examinations.
                embeddings = self.embedding.embed_passages(
                    [passage_text(chunk) for chunk in batch]
                )

                for chunk, embedding in zip(batch, embeddings):
                    chunk.embedding = embedding

                db.commit()
                self._heartbeat(db, document_id)

            document = db.get(Document, document_id)
            document.status = "ready"
            document.error_message = None
            document.heartbeat_at = None
            db.commit()
            return True

        except Exception as error:

            db.rollback()

            document = db.get(Document, document_id)

            if document is not None:
                document.status = "failed"
                document.error_message = str(error)[:2000]
                document.heartbeat_at = None
                db.commit()

            return True

        finally:
            db.close()

    # ------------------------------------------------------------- scans

    @staticmethod
    def _heartbeat(db: Session, document_id: str, clear: bool = False) -> None:
        """Mark the document as being worked on now (or, with clear, as no
        longer being worked on, so the next /continue call picks it up)."""

        document = db.get(Document, document_id)

        if document is not None:
            document.heartbeat_at = None if clear else datetime.utcnow()
            db.commit()

    def read_scanned_pages(
        self,
        db: Session,
        document_id: str,
        file_path: str,
        started: float,
        time_budget: float | None,
    ) -> bool:
        """OCR every scanned page not read yet. Returns False when the time
        budget ran out first (the pages read so far are saved)."""

        if not OcrService.enabled():
            return True

        import fitz

        ocr = OcrService()
        parser = ParserService()

        done = {
            index for (index,) in
            db.query(PageText.page_index).filter(PageText.document_id == document_id).all()
        }

        pdf = fitz.open(file_path)

        try:
            scanned = [
                position
                for position, page in enumerate(pdf, start=1)
                if parser.is_scanned(page, parser._page_text(page))
            ]

            todo = [position for position in scanned if position not in done]

            document = db.get(Document, document_id)
            document.scanned_pages = len(scanned) or None
            document.pages_read = len(scanned) - len(todo) if scanned else None
            document.heartbeat_at = datetime.utcnow()
            db.commit()

            if not todo:
                return True

            def out_of_time() -> bool:
                return (
                    time_budget is not None
                    and time.monotonic() - started > max(10, time_budget - OCR_TAIL_SECONDS)
                )

            pool = ThreadPoolExecutor(max_workers=max(1, settings.OCR_CONCURRENCY))
            pending = {}
            finished_all = True
            # Every run reads at least one page, so a document always moves on.
            saved_this_run = [0]

            def save(position, reading):
                db.merge(PageText(
                    document_id=document_id,
                    page_index=position,
                    text=reading.text,
                    engine=reading.engine,
                    model=reading.model,
                    agreement=reading.agreement,
                    note=reading.note,
                ))
                document = db.get(Document, document_id)
                document.pages_read = (document.pages_read or 0) + 1
                document.heartbeat_at = datetime.utcnow()
                db.commit()
                saved_this_run[0] += 1
                logger.info(
                    "OCR %s page %s: %s %s agreement=%s %.1fs %s",
                    document_id, position, reading.engine, reading.model or "",
                    reading.agreement, reading.seconds, reading.details,
                )

            def collect(timeout):
                ready, _ = wait(list(pending), timeout=timeout, return_when=FIRST_COMPLETED)
                for future in ready:
                    position = pending.pop(future)
                    try:
                        save(position, future.result())
                    except Exception:  # noqa: BLE001 - read again next time
                        logger.exception("OCR failed on page %s of %s", position, document_id)

            def seconds_left():
                if time_budget is None:
                    return None
                return max(1.0, started + time_budget + 50 - time.monotonic())

            try:
                for position in todo:

                    if out_of_time() and (saved_this_run[0] or pending):
                        finished_all = False
                        break

                    page = pdf[position - 1]
                    # Tesseract on this thread (MuPDF objects stay here);
                    # Gemini on the pool, a few pages at a time.
                    tesseract_text = ocr.read_with_tesseract(page) if ocr.mode() != "gemini" else ""

                    if not ocr.gemini_enabled():
                        from app.services.ocr_service import PageReading

                        save(position, PageReading(text=tesseract_text, engine=ENGINE_TESSERACT))
                        continue

                    image = ocr.page_image(page)
                    pending[pool.submit(ocr.read_image, image, tesseract_text)] = position

                    while len(pending) >= max(1, settings.OCR_CONCURRENCY):
                        collect(None)

                while pending:
                    left = seconds_left()
                    if not saved_this_run[0]:
                        left = None
                    elif left is not None and left <= 1:
                        finished_all = False
                        break
                    collect(left)

            finally:
                # Pages still being read when the request must end are
                # simply read again next time.
                pool.shutdown(wait=False, cancel_futures=True)

            remaining = len(todo) - sum(
                1 for _ in db.query(PageText.page_index)
                .filter(PageText.document_id == document_id, PageText.page_index.in_(todo))
            )

            return finished_all and remaining == 0

        finally:
            pdf.close()

    def mark_for_reindex(self, document: Document, db: Session) -> None:

        document.status = "processing"
        document.error_message = None
        document.warnings = None
        document.heartbeat_at = None

        # Pages read by the backup OCR alone are read again by Gemini when
        # it is available now; pages Gemini read are kept.
        if OcrService.gemini_enabled():
            db.query(PageText).filter(
                PageText.document_id == document.id,
                PageText.engine == ENGINE_TESSERACT,
            ).delete()

        db.commit()

    def local_file(self, document: Document, db: Session) -> Path | None:
        """The original file on disk, restored from the database copy when
        the disk was wiped (a restart on a free host). None if it is gone."""

        path = Path(document.file_path)

        if path.is_file():
            return path

        saved = db.get(DocumentFile, document.id)

        if saved is None:
            return None

        restored = self.storage.upload_dir / document.stored_filename
        restored.parent.mkdir(parents=True, exist_ok=True)
        restored.write_bytes(saved.data)

        if document.file_path != str(restored):
            document.file_path = str(restored)
            db.commit()

        return restored

    def delete_document(self, document: Document, db: Session) -> None:
        """Remove the document, its chunks and its file."""

        file_path = document.file_path

        db.delete(document)
        db.commit()

        self.storage.delete_file(file_path)
