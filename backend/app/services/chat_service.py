"""The question-answering pipeline.

    question + history
        → QueryService        standalone question, phrasings, keywords
        → RetrievalService    hybrid search, passages picked, second try
          or OverviewService  a whole instrument, or the library's register
        → (not found?)        honest "not found" + what was searched, no LLM call
        → PromptBuilder       system rules + context + question
        → Gemini              answer (streamed)
        → VerificationService quotes and pages checked against the sources
        → ClaimCheckService   figures and statements checked too (CLAIM_CHECK)

The streaming variant reports each stage as it happens so the UI can show
"Understanding the question → Searching → Writing" instead of a spinner.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core import tuning
from app.core.config import settings
from app.core.timing import Timer, clock
from app.database.database import SessionLocal
from app.prompts.prompt_builder import PromptBuilder
from app.prompts.templates import SMALL_TALK_PROMPT
from app.providers.gemini_provider import RESTART, ChatTurn, LLMNotConfiguredError, LLMUnavailableError
from app.schemas.search import ChatRequest
from app.services.claim_check_service import ClaimCheckService
from app.services.context_builder_service import ContextBuilderService
from app.services.conversation_service import ConversationService
from app.services.llm_service import LLMService
from app.services.overview_service import instrument_notes, register_text, whole_context
from app.services.query_service import QueryPlan, QueryService
from app.services.retrieval_service import Hit, RetrievalResult, RetrievalService
from app.services.verification_service import VerificationService

logger = logging.getLogger(__name__)

RESTART_MESSAGE = "The answer stopped partway, so it is being written again"

NO_CONTEXT_ANSWER = "I couldn't find a rule on this in the library."

# Per-message cap on history sent to Gemini (long answers repeat context).
HISTORY_CHARS = 3000


def sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def hit_location(hit: Hit) -> str:

    chunk = hit.chunk
    name = chunk.document.original_filename if chunk.document else chunk.document_id
    parts = [chunk.section_title or "Untitled passage", name]

    if chunk.page_start is not None:

        if chunk.page_end and chunk.page_end != chunk.page_start:
            parts.append(f"pp. {chunk.page_start}-{chunk.page_end}")
        else:
            parts.append(f"p. {chunk.page_start}")

    return f"{parts[0]} ({', '.join(parts[1:])})"


def build_sources(hits: list[Hit]) -> list[dict]:

    return [
        {
            "document_id": hit.chunk.document_id,
            "filename": (
                hit.chunk.document.original_filename if hit.chunk.document else hit.chunk.document_id
            ),
            "chunk_index": hit.chunk.chunk_index,
            "similarity": round(hit.similarity, 4) if hit.similarity is not None else None,
            "score": round(hit.score, 4) if hit.score is not None else None,
            "section_title": hit.chunk.section_title,
            "page_start": hit.chunk.page_start,
            "page_end": hit.chunk.page_end,
            "page_index": getattr(hit.chunk, "page_index", None),
            "is_neighbor": hit.is_neighbor,
            "text": hit.chunk.text,
        }
        for hit in hits
    ]


def not_found_answer(result: RetrievalResult, plan: QueryPlan, filenames: list[str]) -> str:
    """What was looked for and where, and what to try next. It does not
    list the nearest passages: when nothing answers, those are unrelated."""

    looked_for = [plan.standalone.strip().rstrip("?.! "), *result.searched_again]
    phrases = ", ".join(f"“{phrase}”" for phrase in list(dict.fromkeys(p for p in looked_for if p))[:3])
    lines = [NO_CONTEXT_ANSWER]

    if filenames:
        count = f"{len(filenames)} document" + ("s" if len(filenames) != 1 else "")
        lines.append(
            f"I searched {count} for {phrases}: "
            + "; ".join(filenames[:8])
            + (f"; and {len(filenames) - 8} more" if len(filenames) > 8 else "")
            + ". The rule may be in a document that is not in the library, such as a campus "
            "notice, hostel rules, a fee circular or the academic calendar."
        )

    lines.append(
        "To get an answer:\n\n"
        "- **Add a detail:** your programme, whether it is about students or staff, or the ordinance if you know it.\n"
        "- **Add the document:** once the notice or circular is in the library, I can answer from it.\n"
        "- **Ask the office:** your school or college office can confirm rules that are only in notices."
    )

    return "\n\n".join(lines)


@dataclass
class Prepared:
    """Everything decided before the model is called."""

    plan: QueryPlan
    result: RetrievalResult | None = None
    history: list[ChatTurn] = field(default_factory=list)
    system: str | None = None
    prompt: str | None = None
    # Set when no LLM call is needed (not found).
    fixed_answer: str | None = None
    # Builds the prompt again within a character budget, keeping the most
    # relevant extracts (used for models with a small token allowance).
    compact: Callable[[int], str] | None = None
    # Stage timings for this question.
    timer: Timer = field(default_factory=Timer)

    @property
    def hits(self) -> list[Hit]:
        return self.result.hits if self.result else []

    def query_info(self) -> dict:

        return {
            "standalone": self.plan.standalone,
            "variants": self.plan.variants,
            "keywords": self.plan.keywords,
            "rewritten_by": self.plan.rewritten_by,
            "kind": self.plan.kind,
            # Which model wrote the answer, kept with the saved chat so a
            # weak answer can be traced (empty until it is written).
            "answer_model": self.timer.notes.get("answer_model"),
            "searched_again": self.result.searched_again if self.result else [],
        }

    def confidence(self) -> dict:

        result = self.result

        return {
            "found": self.fixed_answer is None and self.plan.needs_retrieval,
            "top_score": round(result.top_score, 4) if result and result.top_score is not None else None,
            "reranked": bool(result and result.reranked),
            "verdict": result.verdict if result else None,
        }


class ChatService:

    def __init__(self):

        self.query = QueryService()
        self.retrieval = RetrievalService()
        self.context_builder = ContextBuilderService()
        self.llm = LLMService()
        self.prompt_builder = PromptBuilder()
        self.verifier = VerificationService()
        self.claims = ClaimCheckService(self.llm)
        self.conversations = ConversationService()

    # ------------------------------------------------------------- stages

    @staticmethod
    def history_turns(request: ChatRequest, saved: list[ChatTurn] | None = None) -> list[ChatTurn]:
        """The turns sent with the request, or else the saved conversation's."""

        source = (
            [ChatTurn(m.role, m.content) for m in request.history]
            if request.history
            else saved or []
        )

        turns = [
            ChatTurn(t.role, t.content[:HISTORY_CHARS])
            for t in source
            if t.content.strip()
        ]

        keep = settings.HISTORY_MESSAGES

        # turns[-0:] would be every turn, so 0 needs its own case.
        return turns[-keep:] if keep > 0 else []

    def understand(
        self,
        request: ChatRequest,
        db: Session | None = None,
        user_id: str | None = None,
    ) -> Prepared:

        saved = (
            self.conversations.history(db, request.conversation_id, user_id)
            if db is not None and request.conversation_id and not request.history
            else None
        )

        timer = Timer()
        mark = clock()
        history = self.history_turns(request, saved)
        mark = timer.add("load history", mark)
        index = self.retrieval.library(db) if db is not None else None
        mark = timer.add("library index", mark)
        contents = index.contents(self._scope(request)) if index is not None else ""
        plan = self.query.plan(request.query, history, timer=timer, contents=contents)
        timer.add("rewrite question", mark)
        timer.note("rewritten_by", plan.rewritten_by)
        timer.note("kind", plan.kind)

        return Prepared(plan=plan, history=history, timer=timer)

    @staticmethod
    def _scope(request: ChatRequest) -> set[str] | None:
        """The documents this question is limited to, or None for all."""

        if request.document_id:
            return {request.document_id}

        return set(request.document_ids) if request.document_ids is not None else None

    def search(self, prepared: Prepared, request: ChatRequest, db: Session) -> Prepared:

        plan = prepared.plan

        if not plan.needs_retrieval:
            prepared.system = SMALL_TALK_PROMPT.strip()
            prepared.prompt = request.query
            return prepared

        if plan.kind == "overview" and self._whole_instrument(prepared, request, db):
            return prepared

        index = self.retrieval.library(db)
        scope = self._scope(request)
        register = register_text(index, scope) if plan.kind == "list" and index and index.listed(scope) else ""

        if register and plan.register_only:
            self._ask(prepared, request, lambda room: register[:room], kind="list")
            return prepared

        top_k = request.top_k or (
            settings.DISPUTE_TOP_K if request.mode == "dispute" else settings.TOP_K
        )

        prepared.result = self.retrieval.retrieve(
            plan,
            db,
            top_k=top_k,
            document_id=request.document_id,
            document_ids=request.document_ids,
            timer=prepared.timer,
        )
        hits = prepared.result.hits

        if not hits and not register:
            filenames = sorted({
                e.filename for e in (index.entries if index else []) if scope is None or e.document_id in scope
            })
            prepared.fixed_answer = not_found_answer(prepared.result, plan, filenames)
            return prepared

        def context(room: int) -> str:
            left = max(room - len(register) - 2, 0) if register else room
            extracts = self.context_builder.build_context(hits, max_characters=left) if hits else ""
            return "\n\n".join(part for part in (register[:room], extracts) if part)

        notes = instrument_notes(index, [hit.chunk for hit in hits])
        self._ask(prepared, request, context, notes=notes, kind="list" if register else "rule")

        return prepared

    def _whole_instrument(self, prepared: Prepared, request: ChatRequest, db: Session) -> bool:
        """Set up an overview of a named instrument. False when the library
        does not hold it; the question is then searched as usual."""

        ids = list(self._scope(request) or []) or None
        items, hits = self.retrieval.whole(db, prepared.plan.instruments[:1], ids)

        if not hits:
            return False

        prepared.result = RetrievalResult(hits, None, False, nearest=hits[:3], verdict="answered")

        def context(room: int) -> str:
            return whole_context(hits, self.context_builder._render_run, room)[0]

        notes = instrument_notes(self.retrieval.library(db), [hits[0].chunk])
        self._ask(prepared, request, context, notes=notes, kind="overview", room=settings.OVERVIEW_MAX_CHARS)

        return True

    def _ask(
        self,
        prepared: Prepared,
        request: ChatRequest,
        context: Callable[[int], str],
        notes: str = "",
        kind: str = "rule",
        room: int | None = None,
    ) -> None:
        """Fill in the prompts. context lays out the extracts in at most the
        given number of characters, so the prompt can be built again,
        smaller, for a model with a small token allowance."""

        mark = clock()
        standalone = prepared.plan.standalone

        def prompt(extracts: str) -> str:
            return self.prompt_builder.user_prompt(request.query, extracts, standalone, notes)

        def compact(max_chars: int) -> str:
            return prompt(context(max(0, max_chars - len(prompt("")))))

        prepared.system = self.prompt_builder.system_prompt(
            mode=request.mode, has_history=bool(prepared.history), kind=kind
        )
        prepared.prompt = prompt(context(room or settings.CONTEXT_MAX_CHARS))
        prepared.compact = compact
        prepared.timer.add("build prompt", mark)
        prepared.timer.note("prompt_chars", len(prepared.prompt) + len(prepared.system))

    def prepare(self, request: ChatRequest, db: Session, user_id: str | None = None) -> Prepared:

        return self.search(self.understand(request, db, user_id), request, db)

    def save(self, db: Session, request: ChatRequest, answer: str, payload: dict, user_id: str | None = None) -> dict:
        """Store the exchange in chat history when the request asks for it."""

        if not request.save:
            return {}

        return self.conversations.save_exchange(
            db,
            question=request.query,
            answer=answer,
            payload=payload,
            mode=request.mode,
            conversation_id=request.conversation_id,
            user_id=user_id,
        )

    # ------------------------------------------------------------ blocking

    def chat(self, request: ChatRequest, db: Session, user_id: str | None = None) -> dict:

        prepared = self.prepare(request, db, user_id)

        if prepared.fixed_answer is not None:
            answer = prepared.fixed_answer
        else:
            answer = self.llm.generate_answer(
                prepared.prompt, system=prepared.system, history=prepared.history,
                compact=prepared.compact, timer=prepared.timer,
            )

        payload = self._final_payload(prepared, answer)

        if payload["verification"] is not None and tuning.get("CLAIM_CHECK") != "off":
            report = self._check_claims(prepared, answer, payload)
            answer = report.answer if report is not None and report.answer else answer

        try:
            payload.update(self.save(db, request, answer, payload, user_id))
        except Exception:
            logger.exception("Saving the conversation failed")
            db.rollback()

        return payload

    def _final_payload(self, prepared: Prepared, answer: str) -> dict:

        verification = (
            self.verifier.verify(answer, prepared.hits)
            if prepared.hits and prepared.fixed_answer is None
            else None
        )

        return {
            "answer": answer,
            "sources": build_sources(prepared.hits),
            "verification": verification,
            "query": prepared.query_info(),
            "confidence": prepared.confidence(),
        }

    def _check_claims(self, prepared: Prepared, answer: str, payload: dict):
        """Compare the answer's own sentences with the passages. The payload
        takes the result, and the corrected answer when there is one."""

        report = self.claims.check(
            answer, prepared.plan.standalone, prepared.hits,
            quotes_ok=payload["verification"]["status"] != "warning", timer=prepared.timer,
        )

        if report is None:
            return None

        if report.answer:
            payload.update(self._final_payload(prepared, report.answer))

        payload["verification"]["claims"] = report.as_dict()

        return report

    # ----------------------------------------------------------- streaming

    def chat_stream(self, request: ChatRequest, user_id: str | None = None):
        """SSE generator. Opens its own DB session, because the request's
        session may be closed before a streaming response finishes.

        Events: status, query, sources, delta, reset, verification, done,
        error. A reset event means the text sent so far is void: Gemini
        dropped it partway and the answer follows again from the start.
        The done event carries the saved conversation and message ids."""

        def event_stream():

            db = SessionLocal()

            try:
                yield sse_event("status", {"stage": "understanding", "message": "Understanding the question"})
                prepared = self.understand(request, db, user_id)
                yield sse_event("query", prepared.query_info())

                if prepared.plan.needs_retrieval:
                    yield sse_event("status", {"stage": "searching", "message": "Searching the documents"})

                self.search(prepared, request, db)
                yield sse_event("sources", {"sources": build_sources(prepared.hits), "confidence": prepared.confidence()})

                if prepared.fixed_answer is not None:
                    answer = prepared.fixed_answer
                    yield sse_event("delta", {"text": answer})

                else:
                    yield sse_event("status", {"stage": "writing", "message": "Writing the answer"})
                    pieces = []
                    timer = prepared.timer
                    llm_started = clock()
                    first_at = None

                    for piece in self.llm.generate_answer_stream(
                        prepared.prompt, system=prepared.system, history=prepared.history,
                        compact=prepared.compact, timer=timer,
                    ):
                        if first_at is None and piece is not RESTART:
                            first_at = clock()
                        if piece is RESTART:
                            # The model dropped the answer partway (or the
                            # next model took over) and it is being written
                            # again: the reader drops the text shown so far.
                            pieces.clear()
                            yield sse_event("reset", {"message": RESTART_MESSAGE})
                            yield sse_event("status", {"stage": "writing", "message": RESTART_MESSAGE})
                            continue

                        pieces.append(piece)
                        yield sse_event("delta", {"text": piece})

                    answer = "".join(pieces)
                    finished = clock()

                    if first_at is not None:
                        timer.stages["answer: wait for first words"] = (first_at - llm_started) * 1000
                        timer.stages["answer: write the rest"] = (finished - first_at) * 1000
                    else:
                        timer.stages["answer: wait for first words"] = (finished - llm_started) * 1000

                    timer.note("answer_chars", len(answer))

                mark = clock()
                payload = self._final_payload(prepared, answer)
                mark = prepared.timer.add("check quotes", mark)

                if payload["verification"] is not None and tuning.get("CLAIM_CHECK") != "off":
                    yield sse_event("status", {"stage": "checking", "message": "Checking the answer against the documents"})
                    report = self._check_claims(prepared, answer, payload)
                    mark = prepared.timer.add("check claims", mark)

                    if report is not None and report.answer:
                        answer = report.answer
                        yield sse_event("reset", {"message": "Correcting the answer"})
                        yield sse_event("delta", {"text": answer})

                if payload["verification"] is not None:
                    yield sse_event("verification", payload["verification"])

                done = {"finish_reason": "stop"}

                try:
                    done.update(self.save(db, request, answer, payload, user_id))
                except Exception:
                    logger.exception("Saving the conversation failed")
                    db.rollback()

                prepared.timer.add("save chat", mark)
                timings = prepared.timer.as_dict()
                done["timings"] = timings
                # One line per question in the host's logs (warning level,
                # so it shows whatever the log level).
                logger.warning("Question timings: %s", json.dumps(timings))

                yield sse_event("done", done)

            except (LLMNotConfiguredError, LLMUnavailableError) as error:
                yield sse_event("error", {"message": str(error)})

            except Exception as error:
                logger.exception("Chat stream failed")
                yield sse_event("error", {"message": f"Something went wrong: {error}"})

            finally:
                db.close()

        return event_stream()
