from sentence_transformers import SentenceTransformer

from app.core.config import settings


class EmbeddingService:

    _model = None

    def __init__(self):

        if EmbeddingService._model is None:

            print("Loading embedding model...")

            EmbeddingService._model = SentenceTransformer(
                settings.EMBEDDING_MODEL_NAME
            )

            print("Embedding model loaded!")

    def embed_query(
        self,
        text: str,
    ) -> list[float]:

        # bge v1.5 convention: instruction prefix on queries only
        embedding = EmbeddingService._model.encode(
            settings.BGE_QUERY_PREFIX + text,
            normalize_embeddings=True,
        )

        return embedding.tolist()

    def embed_passages(
        self,
        texts: list[str],
    ) -> list[list[float]]:

        # Passages are embedded WITHOUT the query prefix
        embeddings = EmbeddingService._model.encode(
            texts,
            batch_size=settings.EMBED_BATCH_SIZE,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

        return embeddings.tolist()
