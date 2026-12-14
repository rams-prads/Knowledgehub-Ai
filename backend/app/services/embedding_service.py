import logging
import threading

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Local sentence-transformers embeddings (free, no API calls).

    Queries and passages are embedded differently: retrieval models such
    as bge and e5 expect an instruction prefix on queries only. Never
    prefix passages with the query prefix, or retrieval silently degrades.
    """

    _model = None
    _lock = threading.Lock()

    @property
    def model(self):

        if EmbeddingService._model is None:

            with EmbeddingService._lock:

                if EmbeddingService._model is None:

                    from sentence_transformers import SentenceTransformer

                    logger.info("Loading embedding model %s", settings.EMBEDDING_MODEL_NAME)
                    EmbeddingService._model = SentenceTransformer(settings.EMBEDDING_MODEL_NAME)

        return EmbeddingService._model

    @property
    def dimension(self) -> int:

        getter = getattr(self.model, "get_embedding_dimension", None) or getattr(
            self.model, "get_sentence_embedding_dimension"
        )

        return int(getter())

    def embed_query(self, text: str) -> list[float]:

        return self.embed_queries([text])[0]

    def embed_queries(self, texts: list[str]) -> list[list[float]]:

        embeddings = self.model.encode(
            [settings.EMBEDDING_QUERY_PREFIX + text for text in texts],
            normalize_embeddings=True,
            show_progress_bar=False,
        )

        return embeddings.tolist()

    def embed_passages(self, texts: list[str]) -> list[list[float]]:

        embeddings = self.model.encode(
            [settings.EMBEDDING_PASSAGE_PREFIX + text for text in texts],
            batch_size=settings.EMBED_BATCH_SIZE,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

        return embeddings.tolist()
