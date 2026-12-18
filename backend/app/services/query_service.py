"""Query understanding: turn what the user typed into good search queries.

One small Gemini call (the fast model) per question:

- rewrites a follow-up ("and for PhD students?") into a standalone question
  using the conversation so far;
- adds alternative phrasings in the vocabulary rule books use ("removal
  from the rolls" for "expelled"), which the vector search matches far
  better than casual wording;
- pulls out exact keywords and references (Section 12, Ordinance 5) for the
  keyword search;
- spots messages that need no search at all (thanks, greetings, "make that
  shorter").

If the call fails or is switched off, a rule-based fallback keeps search
working, so this step can only ever help.
"""

import logging
import re
from dataclasses import dataclass, field

from app.core import tuning
from app.core.config import settings
from app.core.timing import Timer
from app.providers.gemini_provider import ChatTurn

logger = logging.getLogger(__name__)

REWRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "needs_retrieval": {
            "type": "boolean",
            "description": "false only for greetings, thanks, or requests to reformat the previous answer",
        },
        "standalone_question": {"type": "string"},
        "search_queries": {"type": "array", "items": {"type": "string"}},
        "keywords": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["needs_retrieval", "standalone_question", "search_queries", "keywords"],
}

REWRITE_PROMPT = """You prepare search queries for a system that searches a
university's Act, Statutes, Ordinances and Regulations.

CONVERSATION SO FAR (may be empty):
{history}

LATEST MESSAGE:
{question}

Return JSON with:
- needs_retrieval: false ONLY if the latest message is a greeting, thanks,
  or a request to reformat, shorten or translate the previous answer.
  Anything that asks about a rule, body, procedure, right or deadline is true.
- standalone_question: the latest message rewritten so it makes sense with
  no conversation (resolve "it", "they", "that", "and for X?" from the
  conversation). Keep the user's meaning exactly; do not add assumptions.
  If it is already standalone, repeat it unchanged.
- search_queries: {count} short alternative phrasings of the standalone
  question using the formal vocabulary such documents use (e.g. "removal
  from the rolls" for "kicked out", "Board of Management" for "the board").
- keywords: up to 8 exact terms or references worth keyword-searching
  (names of bodies, defined terms, "Section 12", "Ordinance 5").
"""

# Words that make a short message lean on the previous turn.
FOLLOW_UP_HINTS = re.compile(
    r"^(and|or|but|what about|how about|also|then|so|same|that|this|it|they|those|these)\b",
    re.IGNORECASE,
)

SMALL_TALK = re.compile(
    r"^\s*(hi|hello|hey|thanks|thank you|thx|ok|okay|great|good (morning|afternoon|evening))[\s!.,]*$",
    re.IGNORECASE,
)


@dataclass
class QueryPlan:
    original: str
    standalone: str
    variants: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    needs_retrieval: bool = True
    rewritten_by: str = "none"

    @property
    def all_queries(self) -> list[str]:
        """The standalone question first, then distinct variants."""

        seen = set()
        queries = []

        for query in [self.standalone, *self.variants]:

            key = query.strip().lower()

            if key and key not in seen:
                seen.add(key)
                queries.append(query.strip())

        return queries

    @property
    def keyword_query(self) -> str:

        return " ".join([self.standalone, *self.keywords])


def format_history(history: list[ChatTurn], max_chars: int = 600) -> str:

    lines = []

    for turn in history:

        content = " ".join(turn.content.split())

        if len(content) > max_chars:
            content = content[:max_chars] + "…"

        lines.append(f"{'User' if turn.role == 'user' else 'Assistant'}: {content}")

    return "\n".join(lines) or "(none)"


class QueryService:

    def __init__(self, llm=None):

        self._llm = llm

    @property
    def llm(self):

        if self._llm is None:
            from app.services.llm_service import LLMService

            self._llm = LLMService()

        return self._llm

    def plan(
        self, question: str, history: list[ChatTurn] | None = None, timer: Timer | None = None
    ) -> QueryPlan:

        history = history or []

        if SMALL_TALK.match(question):
            return QueryPlan(question, question, needs_retrieval=False, rewritten_by="rules")

        if tuning.get("QUERY_REWRITE_ENABLED") and settings.GEMINI_API_KEY:

            try:
                return self._plan_with_llm(question, history, timer)

            except Exception as error:  # never let rewriting break search
                logger.warning("Query rewrite failed, using rule-based fallback: %s", error)

                if timer:
                    timer.event("rewrite failed, using rules", error=str(error)[:160])

        return self._plan_with_rules(question, history)

    def _plan_with_llm(self, question: str, history: list[ChatTurn], timer: Timer | None = None) -> QueryPlan:

        extra = {"timer": timer} if timer is not None else {}

        result = self.llm.generate_json(
            REWRITE_PROMPT.format(
                history=format_history(history[-settings.HISTORY_MESSAGES:] if settings.HISTORY_MESSAGES > 0 else []),
                question=question,
                count=max(settings.MULTI_QUERY_COUNT - 1, 0),
            ),
            schema=REWRITE_SCHEMA,
            **extra,
        )

        standalone = (result.get("standalone_question") or "").strip() or question

        variants = [
            q.strip()
            for q in result.get("search_queries", [])
            if isinstance(q, str) and q.strip()
        ][: max(settings.MULTI_QUERY_COUNT - 1, 0)]

        keywords = [
            k.strip()
            for k in result.get("keywords", [])
            if isinstance(k, str) and k.strip()
        ][:8]

        return QueryPlan(
            original=question,
            standalone=standalone,
            variants=variants,
            keywords=keywords,
            needs_retrieval=bool(result.get("needs_retrieval", True)),
            rewritten_by="llm",
        )

    def _plan_with_rules(self, question: str, history: list[ChatTurn]) -> QueryPlan:

        standalone = question
        previous = next((t.content for t in reversed(history) if t.role == "user"), None)

        # A short or pronoun-led follow-up borrows the previous question's
        # topic so search has something to match.
        if previous and (len(question.split()) <= 6 or FOLLOW_UP_HINTS.match(question)):
            standalone = f"{previous} {question}"

        return QueryPlan(question, standalone, rewritten_by="rules")
