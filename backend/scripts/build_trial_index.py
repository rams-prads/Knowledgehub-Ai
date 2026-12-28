"""Make the trial search indexes while a test copy is being built.

    python -m scripts.build_trial_index

Runs on Vercel preview builds only (set TRIAL_INDEX=1 to run it anywhere
else). It reads the stored documents in a READ ONLY transaction, cuts them
the new way, works out the vectors with the app's own search model on the
build machine, and writes them to backend/trial_index/. The database is
never written to, no document text leaves the build, and a failure leaves
the test copy as it was, without a trial index.
"""

import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def read_documents() -> list[dict]:
    """Every ready document as pages, the way indexing reads it."""

    from sqlalchemy import create_engine, text

    from app.core.config import settings
    from app.services.parser_service import ParserService

    engine = create_engine(settings.DATABASE_URL)
    documents = []

    with engine.connect() as db:

        db.execute(text("SET TRANSACTION READ ONLY"))
        rows = db.execute(text(
            "SELECT d.id, d.original_filename, d.stored_filename, f.data FROM documents d "
            "JOIN document_files f ON f.document_id = d.id WHERE d.status = 'ready' ORDER BY d.original_filename"
        )).all()

        for row in rows:

            scans = db.execute(
                text("SELECT page_index, text, note FROM page_texts WHERE document_id = :id"), {"id": row.id},
            ).all()

            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / f"document{Path(row.stored_filename).suffix.lower()}"
                path.write_bytes(bytes(row.data))
                parser = ParserService()
                pages = (
                    parser.extract_pages(str(path), ocr_texts={s.page_index: s.text for s in scans})
                    if path.suffix == ".pdf" else parser.extract(str(path))
                )

            documents.append({"id": row.id, "filename": row.original_filename, "pages": pages})

        db.rollback()

    return documents


def passages(documents: list[dict], style: str) -> list[dict]:

    from app.services.chunking_service import ChunkingService

    chunker = ChunkingService(style)

    return [
        {"id": f"trial_{n}_{chunk['chunk_index']}", "document_id": document["id"],
         "filename": document["filename"], **chunk}
        for n, document in enumerate(documents)
        for chunk in chunker.chunk_pages(document["pages"])
    ]


def texts_to_embed(rows: list[dict], labels: bool) -> list[str]:

    from app.services.document_service import passage_text
    from app.services.library_index import Entry, LibraryIndex
    from app.services.trial_library import passage_label

    index = LibraryIndex([
        Entry(r["id"], r["document_id"], r["chunk_index"], r["section_title"], r["page_start"], r["text"], r["filename"])
        for r in rows
    ]) if labels else None
    texts = []

    for row in rows:
        label = passage_label(index, row["id"])
        text = passage_text(SimpleNamespace(**row))
        texts.append(f"{label}\n{text}" if label else text)

    return texts


def main() -> None:

    if os.environ.get("VERCEL_ENV") != "preview" and not os.environ.get("TRIAL_INDEX"):
        print("Trial index: skipped (not a test copy).")
        return

    import numpy as np

    from app.services.embedding_service import EmbeddingService
    from app.services.trial_library import FOLDER

    started = time.monotonic()
    documents = read_documents()
    embedder = EmbeddingService()
    FOLDER.mkdir(exist_ok=True)

    for name, style, labels in (
        ("windows", "windows", False), ("clauses", "clauses", False), ("labels", "clauses", True),
    ):
        rows = passages(documents, style)
        vectors = np.array(embedder.embed_passages(texts_to_embed(rows, labels)), dtype=np.float32)
        (FOLDER / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        np.save(FOLDER / f"{name}.npy", vectors)
        print(f"Trial index {name}: {len(rows)} passages from {len(documents)} documents, "
              f"{time.monotonic() - started:.0f} s so far.", flush=True)


if __name__ == "__main__":

    try:
        main()
    except Exception as error:  # the test copy still builds without it
        print(f"Trial index: not made ({type(error).__name__}).")
        # Where it failed, without the message: it could quote the
        # database address or a document.
        for frame in traceback.extract_tb(error.__traceback__)[-4:]:
            print(f"  {frame.filename}:{frame.lineno} in {frame.name}")
