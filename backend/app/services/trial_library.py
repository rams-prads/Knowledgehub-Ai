"""A second search index, for trying out before the library is changed.

The test copy of the site shares its database with the live site, so a new
way of cutting or labelling passages can't be tried by indexing the
documents again. Instead the new passages and their vectors are made while
the test copy is built (scripts/build_trial_index.py, which only reads the
database) and kept in files next to the code. The speed test can then
search them with ?library=<variant>. Nothing here writes to the database,
and normal questions never use it.
"""

import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.core import tuning
from app.services.library_index import Entry, LibraryIndex, squash

logger = logging.getLogger(__name__)

FOLDER = Path(__file__).resolve().parents[2] / "trial_index"
_loaded: dict[str, "TrialLibrary"] = {}
_lock = threading.Lock()


def passage_label(index: LibraryIndex | None, chunk_id: str, applies_chars: int = 220) -> str:
    """What a passage belongs to and who it covers, for its vector:
    "Ordinance 11: Conduct and Evaluation of ... Applies to: ..."."""

    key = index.instrument_of.get(chunk_id) if index is not None else None

    if key is None:
        return ""

    item = index.instruments[key]
    label = f"{item.name}: {item.title}"

    if item.applies:
        applies = squash(item.applies)

        if len(applies) > applies_chars:
            applies = applies[:applies_chars].rsplit(" ", 1)[0]

        label += f". Applies to: {applies}"

    return label


class TrialLibrary:

    def __init__(self, passages: list[dict], vectors: np.ndarray, embedder=None):

        # What turns a question into a vector when it is not the app's own
        # search model.
        self.embedder = embedder
        documents = {}
        self.chunks = []

        for row in passages:
            document = documents.setdefault(
                row["document_id"], SimpleNamespace(id=row["document_id"], original_filename=row["filename"]),
            )
            self.chunks.append(SimpleNamespace(
                id=row["id"], document_id=row["document_id"], chunk_index=row["chunk_index"],
                text=row["text"], section_title=row["section_title"], page_start=row["page_start"],
                page_end=row["page_end"], page_index=row["page_index"], document=document,
            ))

        self.vectors = vectors.astype(np.float32)
        self.position = {chunk.id: i for i, chunk in enumerate(self.chunks)}
        self.at = {(chunk.document_id, chunk.chunk_index): chunk for chunk in self.chunks}
        self.index = LibraryIndex([
            Entry(c.id, c.document_id, c.chunk_index, c.section_title, c.page_start, c.text,
                  c.document.original_filename)
            for c in self.chunks
        ])

    def nearest(self, query, limit: int, allowed: set[str] | None = None) -> list[tuple]:
        """(chunk, similarity), nearest first."""

        scores = self.vectors @ np.asarray(query, dtype=np.float32)
        found = []

        for i in np.argsort(-scores, kind="stable"):

            chunk = self.chunks[int(i)]

            if allowed is None or chunk.document_id in allowed:
                found.append((chunk, float(scores[i])))

            if len(found) >= limit:
                break

        return found

    def get(self, ids, query=None) -> list[tuple]:

        rows = [(self.chunks[self.position[i]], self.position[i]) for i in ids if i in self.position]

        if query is None:
            return [(chunk, None) for chunk, _ in rows]

        query = np.asarray(query, dtype=np.float32)

        return [(chunk, float(self.vectors[i] @ query)) for chunk, i in rows]


def available() -> list[str]:

    return sorted(path.stem for path in FOLDER.glob("*.npy")) if FOLDER.is_dir() else []


def active() -> TrialLibrary | None:
    """The trial index this request asked for, or None for the library."""

    name = tuning.get("TRIAL_LIBRARY")

    if not name:
        return None

    with _lock:

        if name not in _loaded:

            if name not in available():
                raise ValueError(f"No trial index called {name}. There are: {', '.join(available()) or 'none'}.")

            passages = json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))
            questions = FOLDER / f"{name}.questions.json"
            embedder = None

            if questions.exists():
                from app.services.gemini_embedding import GeminiEmbedder

                embedder = GeminiEmbedder()
                embedder.known = json.loads(questions.read_text(encoding="utf-8"))

            _loaded[name] = TrialLibrary(passages, np.load(FOLDER / f"{name}.npy"), embedder)
            logger.info("Trial index %s loaded: %s passages", name, len(passages))

        return _loaded[name]
