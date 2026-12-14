"""ONNX Runtime versions of the embedding model and the reranker.

They run the same models as sentence-transformers but through fastembed,
which needs no PyTorch: the install is a few hundred MB instead of a few
GB, and it fits a serverless function. The classes copy the small part of
the sentence-transformers interface the services use (encode, predict),
so the rest of the code does not care which runtime is loaded.
"""

import os

import numpy as np

from app.core.config import settings


def _cache_dir() -> str | None:

    cache_dir = settings.MODEL_CACHE_DIR or None

    if cache_dir:
        # The Hugging Face downloader keeps its own cache and logs under
        # ~/.cache, which is read-only on serverless hosts; keep them with
        # the models instead.
        os.environ.setdefault("HF_HOME", os.path.join(cache_dir, "huggingface"))

    return cache_dir


class OnnxEmbedder:

    def __init__(self, model_name: str):

        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model_name, cache_dir=_cache_dir())
        self._dimension = None

    def get_embedding_dimension(self) -> int:

        if self._dimension is None:
            self._dimension = int(self.encode(["dimension"]).shape[1])

        return self._dimension

    def encode(
        self,
        texts: list[str],
        batch_size: int = 32,
        normalize_embeddings: bool = True,
        show_progress_bar: bool = False,
    ) -> np.ndarray:

        vectors = np.array(list(self._model.embed(list(texts), batch_size=batch_size)), dtype=np.float32)

        if normalize_embeddings and len(vectors):
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            vectors = vectors / np.clip(norms, 1e-12, None)

        return vectors


class OnnxCrossEncoder:

    def __init__(self, model_name: str):

        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(model_name=model_name, cache_dir=_cache_dir())

    def predict(self, pairs, batch_size: int = 16, show_progress_bar: bool = False) -> np.ndarray:
        """Scores for (query, passage) pairs, as raw logits; the reranker
        service turns them into probabilities."""

        pairs = list(pairs)

        if not pairs:
            return np.array([], dtype=np.float32)

        scores = self._model.rerank_pairs(pairs, batch_size=batch_size)

        return np.array(list(scores), dtype=np.float32)
