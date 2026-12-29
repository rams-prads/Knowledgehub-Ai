"""Hybrid retrieval: several first-stage searches fused, then reranked.

    QueryPlan ─┬─ vector search, once per query phrasing  (meaning)
               ├─ library index, BM25 over text and titles (exact terms)
               ├─ section-reference lookup                 ("Section 12", "Ordinance 5")
               └─ the instruments the question belongs to  ("Ordinance 7: Migration")
                         │
              Reciprocal Rank Fusion → top PICKER_POOL candidates
                         │
              a small language model reads them and picks (PassagePicker)
                 none answers → search once more in other words
                         │
              picked hits + their neighbouring chunks (for context)

When the picker cannot be reached (or is switched off), the cross-encoder
reranks the candidates instead and its score decides whether anything was
found. Either way, when nothing answers, the chat layer says so instead of
letting the model guess.
"""

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session, joinedload

from app.core import tuning
from app.core.config import settings
from app.core.timing import Timer, clock
from app.models.chunk import Chunk
from app.services import library_index, trial_library
from app.services.embedding_service import EmbeddingService
from app.services.overview_service import instrument_notes
from app.services.passage_picker import PassagePicker
from app.services.query_service import QueryPlan
from app.services.reranker_service import RerankerService

# "Section 12", "Ordinance 5A", "Statute XII", "clause 3(b)", "Chapter IV"
REFERENCE_RE = re.compile(
    r"\b(section|statute|ordinance|regulation|rule|clause|chapter|article|part|schedule|appendix|annexure)"
    r"\s+(\d+[A-Za-z]?|[IVXLC]+)\b",
    re.IGNORECASE,
)

WORD_RE = re.compile(r"[A-Za-z0-9]+")

logger = logging.getLogger(__name__)

# Passages to read at least, by the picker's verdict.
TOP_UP_TO = {"answered": 3, "partly": 5}

# When the picker finds nothing: passages of the first search it reads again
# beside the second search's, and passages read from an instrument the
# question names.
SECOND_READING = 8
# ... at the top of a shorter list, so each is read with more care.
SECOND_POOL = 24
NAMED_PASSAGES = 3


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
    # The picker's verdict ("answered", "partly", "not_found"), or None when
    # it did not run.
    verdict: str | None = None
    # Extra phrasings tried when the first search found no answer.
    searched_again: list[str] = field(default_factory=list)

    @property
    def confident(self) -> bool:

        if not self.hits:
            return False

        if self.verdict is not None:
            return self.verdict != "not_found"

        if self.reranked and self.top_score is not None:
            return self.top_score >= settings.RERANK_MIN_SCORE

        return True


class RetrievalService:

    def __init__(self):

        self.embedding = EmbeddingService()
        self.reranker = RerankerService()
        self.picker = PassagePicker()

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

        embeddings = self._embed_queries(queries)
        primary = embeddings[0]
        mark = timer.add("embed queries", mark)
        timer.note("search_phrasings", len(queries))

        scope = self._scope_filters(document_id, document_ids)
        index, allowed = self._index(db, document_id, document_ids)
        mark = timer.add("library index", mark)

        use_picker = bool(tuning.get("PASSAGE_PICKER_ENABLED") and settings.GEMINI_API_KEY)

        legs = [self._vector_candidates(db, emb, primary, scope) for emb in embeddings]
        mark = timer.add("vector search", mark)

        if index is not None:
            legs += self._index_candidates(db, index, plan, primary, allowed)
            mark = timer.add("keyword search", mark)
        else:
            legs.append(self._keyword_candidates(db, plan.keyword_query, primary, scope))
            mark = timer.add("keyword search", mark)
            legs.append(self._reference_candidates(db, " ".join([plan.original, plan.standalone]), primary, scope))
            mark = timer.add("reference search", mark)

        if use_picker:
            pool_size = max(tuning.get("PICKER_POOL"), top_k)
        else:
            pool_size = tuning.get("RERANK_POOL") if self.reranker.available else top_k

        pool = self._fuse(legs, pool_size)
        mark = timer.add("fuse", mark)

        if not pool:
            return RetrievalResult([], None, False, [])

        if use_picker:

            try:
                result = self._pick(db, plan, pool, top_k, index, allowed, primary, scope, timer)

            except Exception as error:  # the reranker takes over
                logger.warning("Passage picker unavailable, using the reranker: %s", error)
                timer.event("picker unavailable, using the reranker", error=str(error)[:160])
                pool = pool[: tuning.get("RERANK_POOL")]
                mark = clock()

            else:
                mark = clock()

                if result.hits and with_neighbors:
                    result.hits = self._expand_with_neighbors(db, result.hits)
                    timer.add("neighbour chunks", mark)

                result.hits = self._top_up(result.hits, pool, result.verdict, top_k)

                return result

        reranked = False
        fused = list(pool)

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

        top_score = pool[0].score if reranked else None

        if use_picker and reranked:
            # Standing in for the picker: the small reranker is weak on
            # everyday wording, so half the places go to the search's own
            # order, and a low score alone is not taken as "not there" when
            # the question has known rule-book words.
            hits = self._blend(pool, fused, top_k)
            confident = top_score >= settings.RERANK_MIN_SCORE or bool(plan.official or plan.instruments)
            result = RetrievalResult(
                hits, top_score, reranked, nearest=pool[:3], verdict="partly" if confident else "not_found"
            )

        else:
            hits = pool[:top_k]
            result = RetrievalResult(hits, top_score, reranked, nearest=pool[:3])

        if not result.confident:
            return RetrievalResult([], top_score, reranked, nearest=pool[:3], verdict=result.verdict)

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

    # ------------------------------------------------------- the picker

    def _pick(self, db, plan, pool, top_k, index, allowed, primary, scope, timer) -> RetrievalResult:
        """Let the model choose; when nothing answers, search once more in
        the words it suggests and let it choose again."""

        mark = clock()
        first = self._look(plan, pool, top_k, index, timer)
        mark = timer.add("pick passages", mark)
        timer.note("picker_pool", len(pool))
        chosen = [pool[i] for i in first.picks]
        verdict = first.verdict
        again: list[str] = []

        if verdict != "answered" and first.search_again and tuning.get("SECOND_SEARCH_ENABLED"):

            again = first.search_again
            seen = {hit.chunk.id for hit in pool}
            legs = [
                self._vector_candidates(db, emb, primary, scope)
                for emb in self._embed_queries(again)
            ]

            if index is not None:
                legs += [
                    self._hits_for(db, index.search(phrase, settings.CANDIDATE_POOL, allowed), primary)
                    for phrase in again
                ]

            fresh = [hit for hit in self._fuse(legs, 200) if hit.chunk.id not in seen]
            # What was picked already stays in the running; with nothing
            # picked, the first search's best get a second reading.
            kept = [] if chosen else pool[:SECOND_READING]
            room = max(0, min(tuning.get("PICKER_POOL"), SECOND_POOL) - len(chosen) - len(kept))
            second_pool = chosen + kept + fresh[:room]
            mark = timer.add("second search", mark)

            if fresh:

                try:
                    second = self._look(plan, second_pool, top_k, index, timer)

                except Exception as error:  # keep what the first look gave
                    logger.warning("Second look failed: %s", error)
                    timer.event("second look failed", error=str(error)[:160])

                else:
                    if second.picks:
                        chosen = [second_pool[i] for i in second.picks]
                        verdict = second.verdict

                timer.add("pick passages again", mark)

        if not chosen and plan.named and index is not None:
            # The question names the ordinance or statute, so its closest
            # clauses are read before anyone says "not found". They also
            # correct a question that has the rule wrong.
            chosen = self._named(plan, pool, index, allowed)

            if chosen:
                verdict = "partly"
                timer.note("read_named_instrument", len(chosen))

        timer.note("verdict", verdict)

        if again:
            timer.note("searched_again", again)

        return RetrievalResult(
            hits=chosen,
            top_score=None,
            reranked=False,
            nearest=pool[:3],
            verdict=verdict,
            searched_again=again,
        )

    @staticmethod
    def _named(plan, pool, index, allowed) -> list[Hit]:
        """The search's best passages inside the instruments the question names."""

        keys = {
            (item.document_id, item.kind, item.number)
            for name in plan.named for item in index.find(name, allowed)
        }

        return [hit for hit in pool if index.instrument_of.get(hit.chunk.id) in keys][:NAMED_PASSAGES]

    def _look(self, plan, pool, top_k, index, timer):

        chunks = [hit.chunk for hit in pool]

        return self.picker.pick(
            plan, chunks, top_k, timer, notes=instrument_notes(index, chunks, limit=24, applies_chars=110)
        )

    @staticmethod
    def _top_up(hits: list[Hit], pool: list[Hit], verdict: str | None, top_k: int) -> list[Hit]:
        """A few of the search's own best besides the picks, in case the
        picker missed the rule. They are read alongside and not listed as
        sources."""

        if not hits:
            return hits

        seen = {hit.chunk.id for hit in hits}
        picked = sum(1 for hit in hits if not hit.is_neighbor)
        wanted = min(TOP_UP_TO.get(verdict, 0), top_k) - picked
        extra = [hit for hit in pool if hit.chunk.id not in seen][: max(wanted, 0)]

        return hits + [Hit(hit.chunk, hit.similarity, hit.score, is_neighbor=True) for hit in extra]

    # ------------------------------------------------- the library index

    @staticmethod
    def _index(db, document_id=None, document_ids=None):
        """(index, allowed document ids), or (None, ...) when it cannot be
        built; the database's own keyword search is used then."""

        allowed = {document_id} if document_id else set(document_ids) if document_ids is not None else None
        trial = trial_library.active()

        if trial is not None:
            return trial.index, allowed

        try:
            return library_index.load(db), allowed
        except Exception:
            logger.exception("Library index unavailable, using the database's keyword search")
            db.rollback()
            return None, allowed

    def library(self, db):
        """The library index, or None."""

        return self._index(db)[0]

    def _index_candidates(self, db, index, plan, primary, allowed) -> list[list[Hit]]:

        limit = settings.CANDIDATE_POOL
        wanted = [index.search(plan.search_text, limit, allowed)]

        # The person's own words and the rule books' words, on their own:
        # one long mixed query can drown a short exact one.
        wanted.append(index.search(plan.standalone, limit, allowed))

        for terms in plan.official:
            wanted.append(index.search(terms, 8, allowed))

        references = {
            (kind.lower(), number)
            for kind, number in REFERENCE_RE.findall(" ".join([plan.original, plan.standalone]))
        }

        if references:
            pattern = "|".join(rf"\b{kind}\s+{re.escape(number)}\b" for kind, number in references)
            wanted.append(index.titled(pattern, plan.search_text, limit, allowed))

        for name in plan.instruments:

            items = index.find(name, allowed)

            if items:
                wanted.append(index.within(items, plan.search_text, 8))

        # One database round trip for all of them.
        by_id = {
            hit.chunk.id: hit
            for hit in self._hits_for(db, {e.id: e for leg in wanted for e in leg}.values(), primary)
        }

        return [[by_id[e.id] for e in leg if e.id in by_id] for leg in wanted if leg]

    @staticmethod
    def _hits_for(db, entries, primary) -> list[Hit]:

        ids = [entry.id for entry in entries]

        if not ids:
            return []

        trial = trial_library.active()

        if trial is not None:
            return [Hit(chunk, similarity) for chunk, similarity in trial.get(ids, primary)]

        rows = (
            db.query(Chunk, Chunk.embedding.cosine_distance(primary))
            .options(joinedload(Chunk.document))
            .filter(Chunk.id.in_(ids))
            .all()
        )
        found = {chunk.id: Hit(chunk, 1 - float(distance)) for chunk, distance in rows}

        return [found[i] for i in ids if i in found]

    def _embed_queries(self, texts: list[str]) -> list[list[float]]:

        trial = trial_library.active()

        if trial is not None and trial.embedder is not None:
            return trial.embedder.embed_queries(texts)

        return self.embedding.embed_queries(texts)

    def whole(self, db, names: list[str], document_ids: list[str] | None = None) -> tuple[list, list[Hit]]:
        """Every passage of the named instruments, in order, for an
        overview: (instruments, hits)."""

        index, allowed = self._index(db, None, document_ids)

        if index is None:
            return [], []

        items = [item for name in names for item in index.find(name, allowed)]
        ids = [entry.id for item in items for entry in item.entries]

        if not ids:
            return [], []

        trial = trial_library.active()

        if trial is not None:
            return items, [Hit(chunk, None) for chunk, _ in trial.get(ids)]

        rows = db.query(Chunk).options(joinedload(Chunk.document)).filter(Chunk.id.in_(ids)).all()
        found = {chunk.id: Hit(chunk, None) for chunk in rows}

        return items, [found[i] for i in ids if i in found]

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

        trial = trial_library.active()

        if trial is not None:
            by_similarity = {
                chunk.id: similarity
                for chunk, similarity in trial.nearest(query_embedding, settings.CANDIDATE_POOL)
                if similarity >= settings.MIN_SIMILARITY
            }
            return [Hit(chunk, s) for chunk, s in trial.get(by_similarity, primary_embedding)]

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
    def _blend(first: list[Hit], second: list[Hit], limit: int) -> list[Hit]:
        """Take turns between two orders of the same hits."""

        chosen: list[Hit] = []

        for pair in zip(first, second):

            for hit in pair:

                if len(chosen) < limit and not any(hit is c for c in chosen):
                    chosen.append(hit)

        return chosen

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

        trial = trial_library.active()

        if trial is not None:
            places = {
                (hit.chunk.document_id, i)
                for hit in hits for i in range(hit.chunk.chunk_index - n, hit.chunk.chunk_index + n + 1)
            }
            neighbors = [trial.at[place] for place in places if place in trial.at]
        else:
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

        # Neighbours of the best hit first, so a tight budget keeps those.
        def nearest_hit(chunk) -> int:
            return min(
                rank for rank, hit in enumerate(hits)
                if hit.chunk.document_id == chunk.document_id
                and abs(hit.chunk.chunk_index - chunk.chunk_index) <= n
            )

        for neighbor in sorted(neighbors, key=lambda c: (nearest_hit(c), c.document_id, c.chunk_index)):

            key = (neighbor.document_id, neighbor.chunk_index)

            if key in seen:
                continue

            seen.add(key)
            results.append(Hit(neighbor, inherited.get(key), is_neighbor=True))

        return results
