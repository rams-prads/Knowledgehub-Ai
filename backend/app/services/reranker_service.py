"""Cross-encoder reranking.

The first-stage search (vectors + keywords) is fast but rough: it compares
the question and each passage separately. A cross-encoder reads the
question and the passage together and scores how well the passage answers
it, which is far more accurate. It runs locally on the CPU and costs
nothing; it only re-scores the ~40 candidates the first stage found.

Scores are probabilities in [0, 1]. The best score also tells us when the
documents simply do not cover a question (see RERANK_MIN_SCORE).
"""

import logging
import math
import threading

from app.core import tuning
from app.core.config import settings

logger = logging.getLogger(__name__)

# Passages longer than this are cut; the model reads 512 tokens at most.
MAX_PASSAGE_CHARS = 2000


class RerankerService:

    _model = None
    _failed = False
    _lock = threading.Lock()

    @property
    def available(self) -> bool:

        return bool(tuning.get("RERANKER_ENABLED")) and not RerankerService._failed

    @property
    def loaded(self) -> bool:

        return RerankerService._model is not None

    def _load(self):

        if RerankerService._model is None and not RerankerService._failed:

            with RerankerService._lock:

                if RerankerService._model is None and not RerankerService._failed:

                    try:
                        logger.info(
                            "Loading reranker %s (%s)",
                            settings.RERANKER_MODEL,
                            settings.MODEL_RUNTIME,
                        )

                        if settings.MODEL_RUNTIME == "torch":
                            from sentence_transformers import CrossEncoder

                            RerankerService._model = CrossEncoder(
                                settings.RERANKER_MODEL, max_length=512
                            )

                        else:
                            from app.services.onnx_models import OnnxCrossEncoder

                            RerankerService._model = OnnxCrossEncoder(settings.RERANKER_MODEL)

                    except Exception as error:
                        # Offline first run, out of memory, etc. Search
                        # still works on fused ranking alone.
                        logger.error("Reranker unavailable, continuing without it: %s", error)
                        RerankerService._failed = True

        return RerankerService._model

    def warm_up(self):

        if settings.RERANKER_ENABLED:
            self.score("warm up", ["warm up"])

    def score(self, query: str, passages: list[str]) -> list[float] | None:
        """Relevance of each passage to the query, or None when the
        reranker is switched off or failed to load."""

        if not passages or not self.available:
            return None

        model = self._load()

        if model is None:
            return None

        pairs = [(query, passage[:MAX_PASSAGE_CHARS]) for passage in passages]

        raw = model.predict(pairs, batch_size=16, show_progress_bar=False)
        scores = [float(value) for value in raw]

        # Some checkpoints return logits; squash to probabilities so the
        # threshold means the same thing whichever model is configured.
        if any(score < 0 or score > 1 for score in scores):
            scores = [1 / (1 + math.exp(-score)) for score in scores]

        return scores
