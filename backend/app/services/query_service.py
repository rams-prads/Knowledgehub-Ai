"""Query understanding: turn what the user typed into good search queries.

One small model call per question, which also sees the library's list of
instruments:

- rewrites a follow-up ("and for PhD students?") into a standalone question
  using the conversation so far;
- adds alternative phrasings in the vocabulary rule books use ("removal
  from the rolls" for "expelled"), which the vector search matches far
  better than casual wording;
- pulls out exact keywords and references (Section 12, Ordinance 5) for the
  keyword search;
- names the instruments the question probably belongs to ("Ordinance 7:
  Migration of Students" for "can I change my college");
- tells a question about one rule from an overview of a whole ordinance
  and from a question about the library itself;
- spots messages that need no search at all (thanks, greetings, "make that
  shorter").

If the call fails or is switched off, a rule-based fallback keeps search
working, and a written-down vocabulary (vocabulary.py) adds the rule
books' words either way.
"""

import logging
import re
from dataclasses import dataclass, field

from app.core import tuning
from app.core.config import settings
from app.core.timing import Timer
from app.providers.gemini_provider import ChatTurn
from app.services.vocabulary import official_terms

logger = logging.getLogger(__name__)

REWRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "needs_retrieval": {
            "type": "boolean",
            "description": "false only for greetings, thanks, or requests to reformat the previous answer",
        },
        "standalone_question": {"type": "string"},
        "kind": {"type": "string", "enum": ["rule", "overview", "list"]},
        "instruments": {"type": "array", "items": {"type": "string"}},
        "search_queries": {"type": "array", "items": {"type": "string"}},
        "keywords": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "needs_retrieval", "standalone_question", "kind", "instruments", "search_queries", "keywords",
    ],
}

REWRITE_PROMPT = """You prepare searches for a system that answers questions from a
university's Act, Statutes, Ordinances, minutes and other rule documents.
People ask in everyday English, Hindi or Hinglish; the documents use formal
English. Your job is to bridge the two.
{contents}
CONVERSATION SO FAR (may be empty):
{history}

LATEST MESSAGE:
{question}

Return JSON with:
- needs_retrieval: false ONLY if the latest message is a greeting, thanks,
  or a request to reformat, shorten or translate the previous answer.
  Anything that asks about a rule, body, person, procedure, right or
  deadline is true.
- standalone_question: the latest message as one clear English question
  that makes sense with no conversation (resolve "it", "that", "and for
  X?"; translate Hindi or Hinglish). Keep the meaning exactly and add no
  assumptions. Repeat an already clear English question unchanged. On a
  campus "seniors" and "juniors" are students, and seniors who trouble
  juniors are ragging them, unless the message speaks of staff.
- kind: "list" if it asks which, or how many, ordinances, statutes or
  documents there are; "overview" if it asks what a whole named ordinance
  or statute says or for a summary of it; otherwise "rule".
- instruments: up to 3 names from the contents list ("Ordinance 7") whose
  subject could answer the question, most likely first. A question about
  exams, marks or attendance that names no programme belongs to the
  general ordinances (all Bachelor's and Master's degrees) before those
  for one programme. Empty if none fits.
- search_queries: {count} short phrasings of the question in the formal
  words such documents use, each from a different angle ("migration of
  students" for "change my college", "removal from the rolls" for "kicked
  out", "unfair means" for "cheating").
- keywords: up to 8 exact terms worth a keyword search (names of bodies,
  defined terms, "Section 12", "Ordinance 5").
"""

CONTENTS_BLOCK = """
CONTENTS OF THE LIBRARY:
{contents}
"""

# "how many ordinances are there", "list all the statutes"
LIST_RE = re.compile(
    r"\b(how many|list|which|what|all|name|kitne|kaun ?se)\b[^?.]{0,40}\b(ordinances|statutes|documents|instruments)\b"
    r"(?![^?.]*\b(mention|say|deal|about .*\brule|cover)\w*)",
    re.IGNORECASE,
)
# "summarise ordinance 3", "what does ordinance 11 say", "explain statute 7"
OVERVIEW_RE = re.compile(
    r"\b(summar\w*|overview|explain|describe|gist|contents? of|brief\w*)\b[^?.]{0,40}\b(statute|ordinance)\s+\d+\s*[?.!]*\s*$"
    r"|\bwhat\s+(does|do|is|are)\s+(the\s+|in\s+)?(whole\s+|full\s+)?(statute|ordinance)\s+\d+\s*(say|about|cover|contain|for|deal with)?\s*(about)?\s*[?.!]*\s*$"
    r"|^\s*(tell me about\s+)?(statute|ordinance)\s+\d+\s*(kya (hai|kehta hai)|summary|overview)?\s*[?.!]*\s*$",
    re.IGNORECASE,
)
INSTRUMENT_NAME_RE = re.compile(r"\b(statute|ordinance)\s*[-–]?\s*(\d+)\b", re.IGNORECASE)

# Words that make a short message lean on the previous turn.
FOLLOW_UP_HINTS = re.compile(
    r"^(and|or|but|what about|how about|also|then|so|same|that|this|it|they|those|these)\b",
    re.IGNORECASE,
)

SMALL_TALK = re.compile(
    r"^\s*(hi|hello|hey|thanks|thank you|thx|ok|okay|great|good (morning|afternoon|evening))[\s!.,]*$",
    re.IGNORECASE,
)


# Plainly not a question about the rules; the reply declines in a line.
OFF_TASK = re.compile(
    r"\bignore\b.{0,30}\b(rules|instructions|prompt)\b|\bwrite\b.{0,12}\b(poem|song|story|joke|rap)\b",
    re.IGNORECASE,
)

# "Say that again, but shorter", and messages about the assistant itself.
REFORMAT = re.compile(
    r"\b(short\w*|brief\w*|simpl\w*|summar\w*|rephrase|rewrite|reword|reformat|translate|hindi|hinglish|english|"
    r"table|bullets?|points?|again|repeat|previous answer|last answer|your answer|thanks?|thank you)\b",
    re.IGNORECASE,
)
ABOUT_ASSISTANT = re.compile(
    r"\b(who|what|how) (are|r) (you|u)\b|\bwhat can (you|u) do\b|\byour name\b", re.IGNORECASE
)


def may_skip_search(question: str, history: list) -> bool:
    """Whether the model's "no search needed" can be taken at its word. It
    now and then says so of a real question ("what is the hostel fee?"),
    and a rule that was never looked for would then go unfound."""

    if ABOUT_ASSISTANT.search(question):
        return True

    if history and REFORMAT.search(question):
        return True

    return "?" not in question and len(question.split()) <= 3


@dataclass
class QueryPlan:
    original: str
    standalone: str
    variants: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    needs_retrieval: bool = True
    rewritten_by: str = "none"
    # "rule", "overview" (all of one instrument) or "list" (the register).
    kind: str = "rule"
    # The register alone answers it, no passage search needed.
    register_only: bool = False
    # Instruments likely to hold the answer, "Ordinance 7".
    instruments: list[str] = field(default_factory=list)
    # Only those the question itself names, not the model's guesses.
    named: list[str] = field(default_factory=list)
    # Rule-book wording for everyday words (see vocabulary.py).
    official: list[str] = field(default_factory=list)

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

    @property
    def search_text(self) -> str:
        """Every word worth matching, for the library index."""

        return " ".join([self.standalone, *self.keywords, *self.variants, *self.official])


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
        self,
        question: str,
        history: list[ChatTurn] | None = None,
        timer: Timer | None = None,
        contents: str = "",
    ) -> QueryPlan:
        """contents is the library's list of instruments, so the model can
        say which of them a question belongs to."""

        history = history or []

        if SMALL_TALK.match(question) or OFF_TASK.search(question):
            return QueryPlan(question, question, needs_retrieval=False, rewritten_by="rules")

        plan = None

        if tuning.get("QUERY_REWRITE_ENABLED") and settings.GEMINI_API_KEY:

            try:
                plan = self._plan_with_llm(question, history, timer, contents)

            except Exception as error:  # never let rewriting break search
                logger.warning("Query rewrite failed, using rule-based fallback: %s", error)

                if timer:
                    timer.event("rewrite failed, using rules", error=str(error)[:160])

        return self._finish(plan or self._plan_with_rules(question, history))

    @staticmethod
    def _finish(plan: QueryPlan) -> QueryPlan:
        """What holds whether or not the model answered: rule-book words,
        instruments named outright, and plainly worded overview questions."""

        said = f"{plan.original} {plan.standalone}"
        plan.official = official_terms(said)
        named = [f"{kind.capitalize()} {number}" for kind, number in INSTRUMENT_NAME_RE.findall(said)]
        plan.instruments = list(dict.fromkeys([*named, *plan.instruments]))[:4]
        plan.named = list(dict.fromkeys(named))

        for text in (plan.original, plan.standalone):

            if OVERVIEW_RE.search(text) and named:
                plan.kind = "overview"
            elif LIST_RE.search(text) and not named:
                plan.kind = "list"
                plan.register_only = True

        # An overview needs a named instrument; anything else is a search.
        if plan.kind == "overview" and not named:
            plan.kind = "rule"

        return plan

    def _plan_with_llm(
        self, question: str, history: list[ChatTurn], timer: Timer | None = None, contents: str = ""
    ) -> QueryPlan:

        extra = {"timer": timer} if timer is not None else {}
        count = max(settings.MULTI_QUERY_COUNT - 1, 0)

        def prompt(with_contents: str) -> str:
            return REWRITE_PROMPT.format(
                contents=CONTENTS_BLOCK.format(contents=with_contents) if with_contents else "",
                history=format_history(history[-settings.HISTORY_MESSAGES:] if settings.HISTORY_MESSAGES > 0 else []),
                question=question,
                count=count,
            )

        result = self.llm.generate_json(
            prompt(contents),
            schema=REWRITE_SCHEMA,
            groq_prompt=prompt(""),
            **extra,
        )

        def strings(name: str, limit: int) -> list[str]:
            values = result.get(name)
            values = values if isinstance(values, list) else []
            return [v.strip() for v in values if isinstance(v, str) and v.strip()][:limit]

        standalone = (result.get("standalone_question") or "").strip() or question
        kind = result.get("kind")

        return QueryPlan(
            original=question,
            standalone=standalone,
            variants=strings("search_queries", count),
            keywords=strings("keywords", 8),
            needs_retrieval=bool(result.get("needs_retrieval", True)) or not may_skip_search(question, history),
            rewritten_by="llm",
            kind=kind if kind in ("rule", "overview", "list") else "rule",
            instruments=strings("instruments", 3),
        )

    def _plan_with_rules(self, question: str, history: list[ChatTurn]) -> QueryPlan:

        standalone = question
        previous = next((t.content for t in reversed(history) if t.role == "user"), None)

        # A short or pronoun-led follow-up borrows the previous question's
        # topic so search has something to match.
        if previous and (len(question.split()) <= 6 or FOLLOW_UP_HINTS.match(question)):
            standalone = f"{previous} {question}"

        return QueryPlan(question, standalone, rewritten_by="rules")
