"""Hybrid retrieval: several first-stage searches fused, then reranked.

    QueryPlan ─┬─ vector search, once per query phrasing  (meaning)
               ├─ keyword search, any-word ranked          (exact terms)
               └─ section-reference lookup                 ("Section 12", "Ordinance 5")
                         │
              Reciprocal Rank Fusion → top RERANK_POOL candidates
                         │
              cross-encoder rerank against the standalone question
                         │
              top_k hits + their neighbouring chunks (for context)

Every hit carries a confidence score; when even the best one is weak the
chat layer answers "not found" instead of letting the model guess.
"""

import re
from dataclasses import dataclass

from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session, joinedload

from app.core import tuning
from app.core.config import settings
from app.core.timing import Timer, clock
from app.models.chunk import Chunk
from app.services.embedding_service import EmbeddingService
from app.services.query_service import QueryPlan
from app.services.reranker_service import RerankerService

# "Section 12", "Ordinance 5A", "Statute XII", "clause 3(b)", "Chapter IV"
REFERENCE_RE = re.compile(
    r"\b(section|statute|ordinance|regulation|rule|clause|chapter|article|part|schedule|appendix|annexure)"
    r"\s+(\d+[A-Za-z]?|[IVXLC]+)\b",
    re.IGNORECASE,
)

WORD_RE = re.compile(r"[A-Za-z0-9]+")


@dataclass
class Hit:
    chunk: Chunk
    # Cosine similarity to the standalone question (None if not computed).
    similarity: float | None
    # Reranker probability when the reranker ran, else the fused RRF score.
    score: float | None = None
    is_neighbor: bool = False

    # Older code and tests unpack hits as (chunk, distance).
    def __iter__(self):
        yield self.chunk
        yield 1 - self.similarity if self.similarity is not None else 1.0


@dataclass
class RetrievalResult:
    hits: list[Hit]
    # Best reranker score (or None when the reranker did not run).
    top_score: float | None
    reranked: bool
    # Strongest candidates even when below the confidence floor, so a
    # "not found" answer can still point at the closest provisions.
    nearest: list[Hit]

    @property
    def confident(self) -> bool:

        if not self.hits:
            return False

        if self.reranked and self.top_score is not None:
            return self.top_score >= settings.RERANK_MIN_SCORE

        return True


class RetrievalService:

    def __init__(self):

        self.embedding = EmbeddingService()
        self.reranker = RerankerService()

    # ------------------------------------------------------------ public

    def retrieve(
        self,
        plan: QueryPlan,
        db: Session,
        top_k: int | None = None,
        document_id: str | None = None,
        document_ids: list[str] | None = None,
        with_neighbors: bool = True,
        timer: Timer | None = None,
    ) -> RetrievalResult:

        timer = timer or Timer()
        top_k = min(top_k or settings.TOP_K, settings.MAX_TOP_K)

        # An explicit empty scope can never match anything.
        if document_ids is not None and not document_ids:
            return RetrievalResult([], None, False, [])

        queries = plan.all_queries or [plan.original]
        mark = clock()

        if not self.embedding.loaded:
            self.embedding.model
            mark = timer.add("embed model load", mark)

        embeddings = self.embedding.embed_queries(queries)
        primary = embeddings[0]
        mark = timer.add("embed queries", mark)
        timer.note("search_phrasings", len(queries))

        scope = self._scope_filters(document_id, document_ids)

        legs = [self._vector_candidates(db, emb, primary, scope) for emb in embeddings]
        mark = timer.add("vector search", mark)
        legs.append(self._keyword_candidates(db, plan.keyword_query, primary, scope))
        mark = timer.add("keyword search", mark)
        legs.append(self._reference_candidates(db, " ".join([plan.original, plan.standalone]), primary, scope))
        mark = timer.add("reference search", mark)

        pool_size = tuning.get("RERANK_POOL") if self.reranker.available else top_k
        pool = self._fuse(legs, pool_size)
        mark = timer.add("fuse", mark)

        if not pool:
            return RetrievalResult([], None, False, [])

        reranked = False

        if self.reranker.available and not self.reranker.loaded:
            self.reranker._load()
            mark = timer.add("rerank model load", mark)

        scores = self.reranker.score(
            plan.standalone,
            [self._rerank_text(hit.chunk) for hit in pool],
        )
        mark = timer.add("rerank", mark)
        timer.note("rerank_pool", len(pool))

        if scores is not None:
            reranked = True

            for hit, score in zip(pool, scores):
                hit.score = score

            pool.sort(key=lambda hit: hit.score, reverse=True)

        hits = pool[:top_k]
        top_score = hits[0].score if reranked else None

        result = RetrievalResult(hits, top_score, reranked, nearest=pool[:3])

        if not result.confident:
            return RetrievalResult([], top_score, reranked, nearest=pool[:3])

        if with_neighbors:
            result.hits = self._expand_with_neighbors(db, hits)
            timer.add("neighbour chunks", mark)

        return result

    def retrieve_chunks(
        self,
        query: str,
        db: Session,
        top_k: int = 5,
        document_id: str | None = None,
        document_ids: list[str] | None = None,
    ) -> list[Hit]:
        """Plain-question retrieval (no rewriting), for scripts and tests."""

        plan = QueryPlan(original=query, standalone=query)

        return self.retrieve(plan, db, top_k, document_id, document_ids).hits

    # ---------------------------------------------------------- the legs

    def _scope_filters(self, document_id, document_ids):

        filters = [Chunk.embedding.isnot(None)]

        if document_id:
            filters.append(Chunk.document_id == document_id)

        elif document_ids is not None:
            filters.append(Chunk.document_id.in_(document_ids))

        return filters

    def _vector_candidates(self, db, query_embedding, primary_embedding, scope):
        """Semantic leg: nearest chunks by cosine distance."""

        # Scope filters apply AFTER the HNSW scan; a wider beam keeps
        # selective filters from starving the candidate pool.
        db.execute(text("SET LOCAL hnsw.ef_search = 100"))

        distance = Chunk.embedding.cosine_distance(query_embedding)
        primary_distance = Chunk.embedding.cosine_distance(primary_embedding)

        rows = (
            db.query(Chunk, distance.label("distance"), primary_distance.label("primary"))
            .options(joinedload(Chunk.document))
            .filter(*scope)
            .order_by(distance)
            .limit(settings.CANDIDATE_POOL)
            .all()
        )

        # Pruned on similarity to THIS phrasing; reported as similarity to
        # the standalone question so scores are comparable across legs.
        return [
            Hit(chunk, 1 - float(primary))
            for chunk, dist, primary in rows
            if 1 - float(dist) >= settings.MIN_SIMILARITY
        ]

    def _keyword_candidates(self, db, query, primary_embedding, scope):
        """Lexical leg: ranked ANY-word full-text search.

        plainto_tsquery needs EVERY word to match, so a natural question
        ("what happens if a student misses the exam deadline") found
        nothing. Here the words are OR-ed and ts_rank_cd ranks chunks that
        match more of them (and closer together) higher.
        """

        words = {w.lower() for w in WORD_RE.findall(query) if len(w) > 1}

        if not words:
            return []

        tsquery = func.to_tsquery("english", " | ".join(sorted(words)))
        distance = Chunk.embedding.cosine_distance(primary_embedding)

        rows = (
            db.query(Chunk, distance.label("distance"))
            .options(joinedload(Chunk.document))
            .filter(*scope, Chunk.text_search.op("@@")(tsquery))
            .order_by(func.ts_rank_cd(Chunk.text_search, tsquery, 1).desc())
            .limit(settings.CANDIDATE_POOL)
            .all()
        )

        return [Hit(chunk, 1 - float(dist)) for chunk, dist in rows]

    def _reference_candidates(self, db, query, primary_embedding, scope):
        """Exact-reference leg: "Section 12" finds the section titled
        Section 12 (and not Section 120), whatever the wording around it."""

        references = {
            (kind.lower(), number.upper() if number.isalpha() else number)
            for kind, number in REFERENCE_RE.findall(query)
        }

        if not references:
            return []

        conditions = [
            Chunk.section_title.op("~*")(rf"\m{kind}\s+{re.escape(number)}\M")
            for kind, number in references
        ]

        distance = Chunk.embedding.cosine_distance(primary_embedding)

        rows = (
            db.query(Chunk, distance.label("distance"))
            .options(joinedload(Chunk.document))
            .filter(*scope, or_(*conditions))
            .order_by(Chunk.document_id, Chunk.chunk_index)
            .limit(settings.CANDIDATE_POOL)
            .all()
        )

        return [Hit(chunk, 1 - float(dist)) for chunk, dist in rows]

    # ------------------------------------------------------------ fusion

    def _fuse(self, legs, limit):
        """Reciprocal Rank Fusion: a chunk ranked well by several legs
        beats one ranked first by a single leg."""

        scores: dict[str, float] = {}
        by_id: dict[str, Hit] = {}

        for leg in legs:

            for rank, hit in enumerate(leg, start=1):

                chunk_id = hit.chunk.id
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (settings.RRF_K + rank)

                existing = by_id.get(chunk_id)

                if existing is None:
                    by_id[chunk_id] = Hit(hit.chunk, hit.similarity)

                elif hit.similarity is not None and (
                    existing.similarity is None or hit.similarity > existing.similarity
                ):
                    existing.similarity = hit.similarity

        ranked = sorted(scores, key=scores.get, reverse=True)[:limit]

        fused = []

        for chunk_id in ranked:
            hit = by_id[chunk_id]
            hit.score = scores[chunk_id]
            fused.append(hit)

        return fused

    @staticmethod
    def _rerank_text(chunk) -> str:

        if chunk.section_title and not chunk.text.startswith(chunk.section_title):
            return f"{chunk.section_title}\n{chunk.text}"

        return chunk.text

    # --------------------------------------------------------- neighbours

    def _expand_with_neighbors(self, db, hits: list[Hit]) -> list[Hit]:
        """Fetch every hit's neighbouring chunks in one query and append
        them after the hits (which keep their ranking)."""

        n = settings.NEIGHBOR_CHUNKS

        if n <= 0 or not hits:
            return hits

        conditions = [
            and_(
                Chunk.document_id == hit.chunk.document_id,
                Chunk.chunk_index.between(hit.chunk.chunk_index - n, hit.chunk.chunk_index + n),
            )
            for hit in hits
        ]

        neighbors = (
            db.query(Chunk)
            .options(joinedload(Chunk.document))
            .filter(or_(*conditions))
            .all()
        )

        # A neighbour inherits the best similarity among the hits whose
        # window covers it.
        inherited: dict[tuple, float | None] = {}

        for hit in hits:

            for index in range(hit.chunk.chunk_index - n, hit.chunk.chunk_index + n + 1):

                key = (hit.chunk.document_id, index)
                current = inherited.get(key)

                if key not in inherited or (
                    hit.similarity is not None and (current is None or hit.similarity > current)
                ):
                    inherited[key] = hit.similarity

        results = list(hits)
        seen = {(hit.chunk.document_id, hit.chunk.chunk_index) for hit in hits}

        for neighbor in sorted(neighbors, key=lambda c: (c.document_id, c.chunk_index)):

            key = (neighbor.document_id, neighbor.chunk_index)

            if key in seen:
                continue

            seen.add(key)
            results.append(Hit(neighbor, inherited.get(key), is_neighbor=True))

        return results
