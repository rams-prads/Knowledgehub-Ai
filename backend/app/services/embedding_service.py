from sentence_transformers import SentenceTransformer


class EmbeddingService:

    _model = None

    def __init__(self):

        if EmbeddingService._model is None:

            print("Loading embedding model...")

            EmbeddingService._model = SentenceTransformer(
                "sentence-transformers/all-MiniLM-L6-v2"
            )

            print("Embedding model loaded!")

    def generate_embedding(
        self,
        text: str,
    ) -> list[float]:

        embedding = EmbeddingService._model.encode(text)

        return embedding.tolist()
