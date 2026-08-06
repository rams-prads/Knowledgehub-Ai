from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models.chunk import Chunk
from app.services.embedding_service import EmbeddingService


class RetrievalService:

    def __init__(self):

        self.embedding = EmbeddingService()

    def retrieve_chunks(
        self,
        query: str,
        db: Session,
        top_k: int = 5,
        document_id: str | None = None,
        document_ids: list[str] | None = None,
    ):

        # An explicit empty scope can never match anything
        if document_ids is not None and not document_ids:
            return []

        query_embedding = self.embedding.embed_query(query)

        scope_filters = self._scope_filters(document_id, document_ids)

        vector_leg = self._vector_candidates(
            db, query_embedding, scope_filters
        )
        fts_leg = self._fts_candidates(
            db, query, query_embedding, scope_filters
        )

        hits = self._fuse(vector_leg, fts_leg, top_k)

        if not hits:
            return []

        return self._expand_with_neighbors(db, hits)

    def _scope_filters(self, document_id, document_ids):

        filters = [Chunk.embedding.isnot(None)]

        if document_id:
            filters.append(Chunk.document_id == document_id)

        elif document_ids is not None:
            filters.append(Chunk.document_id.in_(document_ids))

        return filters

    def _vector_candidates(self, db, query_embedding, scope_filters):
        """Semantic leg: nearest chunks by cosine distance, pruned by
        MIN_SIMILARITY."""

        # A document-scope filter is applied AFTER the HNSW scan; raise
        # ef_search so selective filters don't starve the candidate pool.
        db.execute(text("SET hnsw.ef_search = 100"))

        results = (
            db.query(
                Chunk,
                Chunk.embedding.cosine_distance(query_embedding).label(
                    "distance"
                ),
            )
            .options(joinedload(Chunk.document))
            .filter(*scope_filters)
            .order_by(
                Chunk.embedding.cosine_distance(query_embedding)
            )
            .limit(settings.CANDIDATE_POOL)
            .all()
        )

        return [
            (chunk, float(distance))
            for chunk, distance in results
            if 1 - float(distance) >= settings.MIN_SIMILARITY
        ]

    def _fts_candidates(self, db, query, query_embedding, scope_filters):
        """Lexical leg: full-text search, so exact section numbers,
        dates, and names always hit regardless of semantic similarity.
        Cosine distance is selected too so every candidate carries a
        real similarity for reporting."""

        tsquery = func.plainto_tsquery("english", query)

        results = (
            db.query(
                Chunk,
                Chunk.embedding.cosine_distance(query_embedding).label(
                    "distance"
                ),
            )
            .options(joinedload(Chunk.document))
            .filter(
                *scope_filters,
                Chunk.text_search.op("@@")(tsquery),
            )
            .order_by(
                func.ts_rank_cd(Chunk.text_search, tsquery).desc()
            )
            .limit(settings.CANDIDATE_POOL)
            .all()
        )

        return [
            (chunk, float(distance))
            for chunk, distance in results
        ]

    def _fuse(self, vector_leg, fts_leg, top_k):
        """Reciprocal Rank Fusion across both legs."""

        scores: dict[str, float] = {}
        by_id: dict[str, tuple] = {}

        for leg in (vector_leg, fts_leg):

            for rank, (chunk, distance) in enumerate(leg, start=1):

                scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (
                    settings.RRF_K + rank
                )

                existing = by_id.get(chunk.id)

                if existing is None or distance < existing[1]:
                    by_id[chunk.id] = (chunk, distance)

        ranked = sorted(
            scores,
            key=lambda chunk_id: scores[chunk_id],
            reverse=True,
        )

        return [by_id[chunk_id] for chunk_id in ranked[:top_k]]

    def _expand_with_neighbors(self, db, hits):
        """Fetch every hit's neighbor chunks in a single query and merge
        them in, preserving fused ranking (hits first)."""

        n = settings.NEIGHBOR_CHUNKS

        conditions = [
            and_(
                Chunk.document_id == chunk.document_id,
                Chunk.chunk_index.between(
                    chunk.chunk_index - n,
                    chunk.chunk_index + n,
                ),
            )
            for chunk, _ in hits
        ]

        neighbors = (
            db.query(Chunk)
            .options(joinedload(Chunk.document))
            .filter(or_(*conditions))
            .all()
        )

        # Each neighbor inherits the best (smallest) distance among the
        # hits whose window covers it.
        neighbor_distance: dict[tuple, float] = {}

        for chunk, distance in hits:

            for index in range(
                chunk.chunk_index - n,
                chunk.chunk_index + n + 1,
            ):

                key = (chunk.document_id, index)

                if (
                    key not in neighbor_distance
                    or distance < neighbor_distance[key]
                ):
                    neighbor_distance[key] = distance

        results = []
        seen = set()

        for chunk, distance in hits:

            key = (chunk.document_id, chunk.chunk_index)
            seen.add(key)
            results.append((chunk, distance))

        for neighbor in neighbors:

            key = (neighbor.document_id, neighbor.chunk_index)

            if key in seen:
                continue

            seen.add(key)
            results.append((neighbor, neighbor_distance[key]))

        return results
