"""The question-answering pipeline.

    question + history
        → QueryService        standalone question, phrasings, keywords
        → RetrievalService    hybrid search, rerank, confidence
        → (not found?)        honest "not found" + nearest provisions, no LLM call
        → PromptBuilder       system rules + context + question
        → Gemini              answer (streamed)
        → VerificationService quotes and pages checked against the sources

The streaming variant reports each stage as it happens so the UI can show
"Understanding the question → Searching → Writing" instead of a spinner.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.timing import Timer, clock
from app.database.database import SessionLocal
from app.prompts.prompt_builder import PromptBuilder
from app.prompts.templates import SMALL_TALK_PROMPT
from app.providers.gemini_provider import RESTART, ChatTurn, LLMNotConfiguredError, LLMUnavailableError
from app.schemas.search import ChatRequest
from app.services.context_builder_service import ContextBuilderService
from app.services.conversation_service import ConversationService
from app.services.llm_service import LLMService
from app.services.query_service import QueryPlan, QueryService
from app.services.retrieval_service import Hit, RetrievalResult, RetrievalService
from app.services.verification_service import VerificationService

logger = logging.getLogger(__name__)

RESTART_MESSAGE = "The answer stopped partway, so it is being written again"

NO_CONTEXT_ANSWER = "I couldn't find this in the indexed documents."

NOT_FOUND_HINT = (
    "Try the exact term the rules use (for example \"Board of Management\" "
    "rather than \"the board\"), or name the instrument (\"Ordinance 11\")."
)

# Per-message cap on history sent to Gemini (long answers repeat context).
HISTORY_CHARS = 3000
# Allowance for one extract's [Document | Section | Page] header line.
EXTRACT_HEADER_CHARS = 200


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


def not_found_answer(result: RetrievalResult) -> str:

    answer = NO_CONTEXT_ANSWER

    if result.nearest:
        closest = "\n".join(f"- {hit_location(hit)}" for hit in result.nearest)
        answer += (
            "\n\nNone of the passages I found answers it directly. "
            f"The closest provisions were:\n\n{closest}"
        )

    return f"{answer}\n\n{NOT_FOUND_HINT}"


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
        }

    def confidence(self) -> dict:

        result = self.result

        return {
            "found": bool(result and result.hits),
            "top_score": round(result.top_score, 4) if result and result.top_score is not None else None,
            "reranked": bool(result and result.reranked),
        }


class ChatService:

    def __init__(self):

        self.query = QueryService()
        self.retrieval = RetrievalService()
        self.context_builder = ContextBuilderService()
        self.llm = LLMService()
        self.prompt_builder = PromptBuilder()
        self.verifier = VerificationService()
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
        plan = self.query.plan(request.query, history, timer=timer)
        timer.add("rewrite question", mark)
        timer.note("rewritten_by", plan.rewritten_by)

        return Prepared(plan=plan, history=history, timer=timer)

    def search(self, prepared: Prepared, request: ChatRequest, db: Session) -> Prepared:

        if not prepared.plan.needs_retrieval:
            prepared.system = SMALL_TALK_PROMPT.strip()
            prepared.prompt = request.query
            return prepared

        top_k = request.top_k or (
            settings.DISPUTE_TOP_K if request.mode == "dispute" else settings.TOP_K
        )

        prepared.result = self.retrieval.retrieve(
            prepared.plan,
            db,
            top_k=top_k,
            document_id=request.document_id,
            document_ids=request.document_ids,
            timer=prepared.timer,
        )
        mark = clock()

        if not prepared.result.hits:
            prepared.fixed_answer = not_found_answer(prepared.result)
            return prepared

        context = self.context_builder.build_context(prepared.result.hits)

        prepared.system = self.prompt_builder.system_prompt(
            mode=request.mode, has_history=bool(prepared.history)
        )
        prepared.prompt = self.prompt_builder.user_prompt(
            request.query, context, prepared.plan.standalone
        )
        prepared.compact = self._compactor(request, prepared)
        prepared.timer.add("build prompt", mark)
        prepared.timer.note("prompt_chars", len(prepared.prompt) + len(prepared.system or ""))

        return prepared

    def _compactor(self, request: ChatRequest, prepared: Prepared) -> Callable[[int], str]:
        """A function that rebuilds the user prompt in at most max_chars,
        keeping the highest-ranked extracts (hits are in relevance order)."""

        hits = prepared.hits

        def compact(max_chars: int) -> str:

            frame = len(self.prompt_builder.user_prompt(request.query, "", prepared.plan.standalone))
            room = max(0, max_chars - frame)
            chosen = []
            used = 0

            for hit in hits:

                # The extract text plus its [Document | Section | Page] header.
                size = len(hit.chunk.text) + EXTRACT_HEADER_CHARS

                if used + size > room:
                    continue

                chosen.append(hit)
                used += size

            context = self.context_builder.build_context(chosen, max_characters=room) if chosen else ""

            return self.prompt_builder.user_prompt(request.query, context, prepared.plan.standalone)

        return compact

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
                compact=prepared.compact,
            )

        payload = self._final_payload(prepared, answer)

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
