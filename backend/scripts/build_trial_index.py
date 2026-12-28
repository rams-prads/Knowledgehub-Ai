"""Make the trial search indexes while a test copy is being built.

    python -m scripts.build_trial_index

Runs on Vercel preview builds only (set TRIAL_INDEX=1 to run it anywhere
else). It reads the stored documents in a READ ONLY transaction, cuts them
the new way, works out the vectors with the app's own search model on the
build machine, and writes them to backend/trial_index/. The database is
never written to, and a failure leaves the test copy as it was, without a
trial index.

With GEMINI_TRIAL on, part of the two public rule books (never any other
document) also goes to Google's Gemini Embedding 2, to compare it with
today's search model on the same passages. That takes most of a day's free
embedding allowance, so the vectors are kept in the build cache.
"""

import hashlib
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


# (name, how the text is cut, labels in the vectors). "windows" is today's
# way. Each takes about eight minutes of building the first time.
# Tried on 28 December: "windows" gave exactly the live library's results,
# and labels were a little ahead of clauses alone, so only they are built.
#   ("windows", "windows", False), ("clauses", "clauses", False)
VARIANTS = (("labels", "clauses", True),)
# Send passages to Gemini Embedding 2 in this build.
GEMINI_TRIAL = True
# The only documents that may go: the published Act, Statutes and
# Ordinances, and Ordinance 10, known by their exact contents.
PUBLIC_FILES = {
    "986a25430889a2caa57b2b0602de15786bd998fd08d23def6a70fdb3fe176f57",
    "df24d420db8a90a78569492b9de4ebba6998c8d559531bdb0e18554f2db91985",
}
# With the 86 test questions this stays under 1,000 texts a day.
GEMINI_PASSAGES = 880
CACHE = ROOT.parent / "frontend" / "node_modules" / ".cache" / "trial-index"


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

            documents.append({"id": row.id, "filename": row.original_filename, "pages": pages,
                              "public": hashlib.sha256(bytes(row.data)).hexdigest() in PUBLIC_FILES})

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


def cache_file(texts: list[str]) -> Path:
    """Where the vectors of these texts are kept from build to build. Only
    numbers are kept there, never the text."""

    CACHE.mkdir(parents=True, exist_ok=True)

    return CACHE / (hashlib.sha256("\0".join(texts).encode()).hexdigest()[:24] + ".npy")


def gemini_trial(rows: list[dict], texts: list[str], vectors, public: set[str], folder: Path, embedder=None) -> str:
    """The same passages twice: "part" with today's vectors and "gemini"
    with Google's. Every page a test question needs is in, and the rest is
    picked by a fixed shuffle."""

    import numpy as np

    from app.api.routes.bench import load_questions
    from app.services.gemini_embedding import GeminiEmbedder, as_passage, as_query
    from app.services.query_service import QueryPlan, QueryService

    asked = [q for q in load_questions().values() if q.get("expected_pages") and q.get("answerable", True)]
    needed = {page for q in asked for page in q["expected_pages"]}
    places = [i for i, row in enumerate(rows) if row["document_id"] in public]

    if not places:
        return "none of the stored documents is one of the two public rule books"

    def order(i):
        pages = range(rows[i]["page_start"] or 0, (rows[i]["page_end"] or rows[i]["page_start"] or 0) + 1)
        return not needed & set(pages), hashlib.sha256(rows[i]["text"].encode()).hexdigest()

    kept = sorted(sorted(places, key=order)[:GEMINI_PASSAGES])
    part = [rows[i] for i in kept]
    phrases = sorted({
        phrase for q in asked
        for phrase in QueryService._finish(QueryPlan(q["question"], q["question"], rewritten_by="rules")).all_queries
    })
    sent = [as_passage(rows[i]["section_title"], texts[i]) for i in kept] + [as_query(p) for p in phrases]
    stored = cache_file(["gemini", *sent])

    if stored.exists():
        found = np.load(stored)
        note = "from the build cache"
    else:
        found = np.array((embedder or GeminiEmbedder()).embed(sent), dtype=np.float32)
        np.save(stored, found)
        note = "new"

    for name, matrix in (("part", vectors[kept]), ("gemini", found[:len(kept)])):
        (folder / f"{name}.json").write_text(json.dumps(part, ensure_ascii=False), encoding="utf-8")
        np.save(folder / f"{name}.npy", matrix)

    known = {phrase: found[len(kept) + n].tolist() for n, phrase in enumerate(phrases)}
    (folder / "gemini.questions.json").write_text(json.dumps(known), encoding="utf-8")

    return f"{len(kept)} of {len(places)} public passages, {len(phrases)} questions, {note}"


def main() -> None:

    if os.environ.get("VERCEL_ENV") != "preview" and not os.environ.get("TRIAL_INDEX"):
        print("Trial index: skipped (not a test copy).")
        return

    import numpy as np

    from app.core.config import settings
    from app.services.embedding_service import EmbeddingService
    from app.services.trial_library import FOLDER

    started = time.monotonic()
    documents = read_documents()
    embedder = EmbeddingService()
    FOLDER.mkdir(exist_ok=True)

    for name, style, labels in VARIANTS:
        rows = passages(documents, style)
        texts = texts_to_embed(rows, labels)
        stored = cache_file([settings.EMBEDDING_MODEL_NAME, *texts])

        if stored.exists():
            vectors = np.load(stored)
        else:
            vectors = np.array(embedder.embed_passages(texts), dtype=np.float32)
            np.save(stored, vectors)

        (FOLDER / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        np.save(FOLDER / f"{name}.npy", vectors)
        print(f"Trial index {name}: {len(rows)} passages from {len(documents)} documents, "
              f"{time.monotonic() - started:.0f} s so far.", flush=True)

    if GEMINI_TRIAL:

        try:
            public = {d["id"] for d in documents if d["public"]}
            print("Trial index gemini:", gemini_trial(rows, texts, vectors, public, FOLDER), flush=True)
        except Exception as error:  # the other indexes stay
            print(f"Trial index gemini: not made ({type(error).__name__}, code {getattr(error, 'code', None)}).")


if __name__ == "__main__":

    try:
        main()
    except Exception as error:  # the test copy still builds without it
        print(f"Trial index: not made ({type(error).__name__}).")
        # Where it failed, without the message: it could quote the
        # database address or a document.
        for frame in traceback.extract_tb(error.__traceback__)[-4:]:
            print(f"  {frame.filename}:{frame.lineno} in {frame.name}")
