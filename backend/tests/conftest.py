"""Shared test setup.

Unit tests need no database, no model download and no API key. Tests
marked ``db`` run against a real PostgreSQL + pgvector database named by
TEST_DATABASE_URL and are skipped when it is unset, e.g.

    TEST_DATABASE_URL=postgresql://kh:kh@localhost:5432/knowledgehub_test pytest
"""

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Settings are read at import time, so pin them before any app import.
# The test database wins over whatever .env holds, so a test run can never
# touch the real data.
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

os.environ.setdefault("GEMINI_API_KEY", "")


# --------------------------------------------------------------------------
# Database-backed fixtures (only used by tests marked "db")
# --------------------------------------------------------------------------

import hashlib  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402

import numpy as np  # noqa: E402
import pytest  # noqa: E402

FAKE_DIM = 96
WORD = re.compile(r"[a-z0-9]+")
STOP = {
    "the", "a", "an", "of", "to", "in", "and", "or", "is", "be", "for", "by", "on",
    "what", "who", "how", "does", "do", "shall", "with", "at", "it", "this", "that",
    "represent", "sentence", "searching", "relevant", "passages",
}


def words(text):
    return [w for w in WORD.findall(text.lower()) if w not in STOP]


class FakeEmbedder:
    """Deterministic bag-of-words vectors: texts sharing words are close."""

    def get_embedding_dimension(self):
        return FAKE_DIM

    def encode(self, texts, **kwargs):
        single = isinstance(texts, str)
        rows = []

        for text in [texts] if single else texts:
            vector = np.zeros(FAKE_DIM)

            for word in words(text):
                vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % FAKE_DIM] += 1.0

            norm = np.linalg.norm(vector)
            rows.append(vector / norm if norm else vector + 1 / math.sqrt(FAKE_DIM))

        array = np.array(rows)
        return array[0] if single else array


class FakeReranker:
    """Share of the query's words present in the passage."""

    def predict(self, pairs, **kwargs):
        scores = []

        for query, passage in pairs:
            q = set(words(query))
            p = set(words(passage))
            scores.append(len(q & p) / len(q) if q else 0.0)

        return np.array(scores)


class FakeLLM:
    """Answers by quoting the first passage of the context it was given."""

    def __init__(self):
        self.calls = []

    def _answer(self, prompt):
        """Quote the first line of the context block that shares the most
        words with the question, citing its page."""

        context, _, question = prompt.partition("USER QUESTION")
        asked = set(words(question))
        blocks = re.findall(r"(\[Document:[^\]]*\])\n(.+?)(?:\n\n|\Z)", context, re.S)

        if not blocks:
            return "The documents do not cover this."

        header, body = max(blocks, key=lambda b: len(asked & set(words(b[1]))))
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        quote = max(lines, key=lambda line: len(asked & set(words(line))))
        page = re.search(r"Pages?: (\d+)", header)
        cite = f" (p. {page.group(1)})" if page else ""
        return f"The documents provide:\n\n> {quote}\n\nCited{cite}"

    def generate(self, prompt, system=None, history=None, models=None, deadline=None):
        self.calls.append({"prompt": prompt, "system": system, "history": history})
        return self._answer(prompt)

    def generate_stream(self, prompt, system=None, history=None, models=None, deadline=None, silence=None):
        self.calls.append({"prompt": prompt, "system": system, "history": history})
        answer = self._answer(prompt)

        for i in range(0, len(answer), 20):
            yield answer[i:i + 20]

    def generate_json(self, prompt, schema, system=None, models=None, budget=None):
        raise RuntimeError("rewriting is exercised separately")


@pytest.fixture(scope="session")
def database_url():
    url = os.environ.get("TEST_DATABASE_URL")

    if not url:
        pytest.skip("set TEST_DATABASE_URL to run database tests")

    return url


@pytest.fixture(scope="session")
def migrated_database(database_url):
    """A fresh schema built by the real Alembic migrations."""

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    engine = create_engine(database_url)

    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS page_texts, upload_parts, messages, conversations, users, document_files, chunks, documents, alembic_version CASCADE"))

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    command.upgrade(config, "head")

    yield engine

    engine.dispose()


@pytest.fixture()
def fake_models(monkeypatch):
    from app.services.embedding_service import EmbeddingService
    from app.services.llm_service import LLMService
    from app.services.reranker_service import RerankerService

    llm = FakeLLM()

    monkeypatch.setattr(EmbeddingService, "_model", FakeEmbedder())
    monkeypatch.setattr(RerankerService, "_model", FakeReranker())
    monkeypatch.setattr(RerankerService, "_failed", False)
    monkeypatch.setattr(LLMService, "_provider", llm)

    return llm


@pytest.fixture()
def client(migrated_database, fake_models, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy import text

    from app.core.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "QUERY_REWRITE_ENABLED", False)
    monkeypatch.setattr(settings, "RERANK_MIN_SCORE", 0.3)
    monkeypatch.setattr(settings, "MIN_SIMILARITY", 0.0)

    with migrated_database.begin() as connection:
        connection.execute(text("TRUNCATE TABLE page_texts, upload_parts, messages, conversations, document_files, chunks, documents, users CASCADE"))

    import main

    with TestClient(main.app) as test_client:
        yield test_client
