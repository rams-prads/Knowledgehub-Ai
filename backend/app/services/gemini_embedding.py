"""Google's Gemini Embedding 2, for the trial index only.

Used to compare it with today's search model; the library itself never
goes through it. Texts are paced to stay inside the free limits (100 a
minute, 1,000 a day), which are counted apart from the answer models'.
"""

import logging
import threading
import time

from google import genai
from google.genai import types

from app.core.config import settings

logger = logging.getLogger(__name__)

MODEL = "gemini-embedding-2"
DIMENSIONS = 768
BATCH = 20
# Seconds from one batch to the next: about 70 texts a minute.
PAUSE = 17.0


def as_query(text: str) -> str:

    return f"task: question answering | query: {text}"


def as_passage(title: str | None, text: str) -> str:

    return f"title: {title or 'none'} | text: {text}"


class GeminiEmbedder:

    def __init__(self, client=None, pause: float = PAUSE):

        self._client = client
        self.pause = pause
        self.known: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    @property
    def client(self):

        if self._client is None:
            self._client = genai.Client(
                api_key=settings.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=30_000),
            )

        return self._client

    def _embed(self, texts: list[str]) -> list[list[float]]:

        # One Content for each text: plain strings in a list would come
        # back as a single vector for all of them together.
        reply = self.client.models.embed_content(
            model=MODEL,
            contents=[types.Content(role="user", parts=[types.Part(text=text)]) for text in texts],
            config=types.EmbedContentConfig(output_dimensionality=DIMENSIONS),
        )
        vectors = [item.values for item in reply.embeddings or []]

        if len(vectors) != len(texts):
            raise RuntimeError(f"{len(texts)} texts sent, {len(vectors)} vectors back")

        found = []

        for vector in vectors:
            size = sum(v * v for v in vector) ** 0.5 or 1.0
            found.append([v / size for v in vector])

        return found

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Many texts, paced; a full minute's allowance is waited for."""

        found: list[list[float]] = []

        for start in range(0, len(texts), BATCH):

            if start:
                time.sleep(self.pause)

            batch = texts[start:start + BATCH]

            for attempt in range(4):

                try:
                    found += self._embed(batch)
                    break
                except Exception as error:
                    if attempt == 3 or getattr(error, "code", None) not in (429, 500, 503):
                        raise
                    time.sleep(4 * self.pause)

        return found

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        """Questions, from the ones already known where possible."""

        with self._lock:

            for text in texts:
                if text not in self.known:
                    self.known[text] = self._embed([as_query(text)])[0]

            return [self.known[text] for text in texts]
