"""Check what an answer says, not only what it quotes.

The quote check (verification_service) proves that quoted words exist. It
says nothing about the sentences around them: "5 working days" can be
written above a quote that says fifteen. Two checks cover those sentences:

1. Every figure, date, percentage and ordinance number in the answer has to
   stand in the passages that were read (or in the question). No model is
   asked, so it is free and instant.
2. A small model reads the answer's statements next to the passages and
   names any the passages contradict. It has to copy out the words that
   prove it, and those words are looked up in the passages: a correction
   without proof is ignored, so the check cannot turn a right answer wrong
   on a hunch.

CLAIM_CHECK: "off", "smart" (the model is asked only when the first check
or the quote check found something), or "always".
"""

import logging
import re
from dataclasses import dataclass, field

from app.core import tuning
from app.core.config import settings
from app.core.timing import Timer
from app.services.verification_service import VerificationService, normalise

logger = logging.getLogger(__name__)

NUMBER_WORDS = {
    word: str(value) for value, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen twenty".split()
    )
}
TENS = {w: n for w, n in zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10))}
MULTIPLES = {"once": "1", "twice": "2", "thrice": "3", "half": "50", "hundred": "100", "first": "1", "second": "2",
             "third": "3", "fourth": "4", "fifth": "5", "quarter": "4"}

NUMBER_RE = re.compile(r"\d+(?:,\d{2,3})*(?:\.\d+)?")
WORD_NUMBER_RE = re.compile(
    r"\b(?:(" + "|".join(TENS) + r")(?:[- ](" + "|".join(list(NUMBER_WORDS)[1:10]) + r"))?|("
    + "|".join([*NUMBER_WORDS, *MULTIPLES]) + r"))\b", re.IGNORECASE,
)
# What a citation names is checked by the quote and page check.
CITATION_RE = re.compile(
    r"\((?=[^()]*(?:\bpp?\.|\bpages?\b|\.pdf|\.txt|\.docx|clause|statute|ordinance))[^()]*(?:\([^()]*\)[^()]*)*\)"
    r"|\bpp?\.\s*\d+(?:\s*[-–]\s*\d+)?|\bpages?\s+\d+(?:\s*[-–]\s*\d+)?",
    re.IGNORECASE,
)
CLAUSE_RE = re.compile(r"\b(?:clauses?|sections?|sub-clauses?|items?|rules?)\s+[\d.]+[\dA-Za-z().]*", re.IGNORECASE)
LIST_NUMBER_RE = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+")
SENTENCE_RE = re.compile(r"(?<=[.!?])[\"”*)]*\s+(?=[A-Z0-9*“\"(])")
SHORT_FORMS = re.compile(r"\b(?:Prof|Dr|Mr|Mrs|Ms|No|Rs|vs|viz|etc|p|pp|i\.e|e\.g|Ph\.D|B\.Tech|[A-Z])\.$")

MAX_CLAIMS = 24

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "problems": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "integer"},
                    "proof": {"type": "string"},
                    "corrected": {"type": "string"},
                },
                "required": ["statement", "proof", "corrected"],
            },
        },
    },
    "required": ["problems"],
}

CHECK_PROMPT = """You check an answer about a university's rules against the passages it was
written from. Find statements that the passages CONTRADICT: a wrong figure,
date, body, person, programme or condition, "may" for "shall", a rule for
staff given to students, or a rule of one ordinance given to another.

QUESTION: {question}

PASSAGES:
{passages}

STATEMENTS OF THE ANSWER:
{claims}

Return JSON {{"problems": [...]}}. For each contradicted statement:
- statement: its number.
- proof: the words of the passage that contradict it, copied exactly, one
  sentence or part of one.
- corrected: the same statement with only the wrong part put right.
A statement that is incomplete, summarised, or worded differently but true
is NOT a problem. Neither is one the passages do not mention. Most answers
have no problem: then return an empty list.
"""


@dataclass
class ClaimReport:
    checked: int = 0
    # Statements put right: {"was", "now", "proof"}.
    corrected: list[dict] = field(default_factory=list)
    # Statements with a figure that stands in no passage read.
    unsupported: list[str] = field(default_factory=list)
    by_model: bool = False
    answer: str | None = None

    def as_dict(self) -> dict:
        return {
            "checked": self.checked, "corrected": self.corrected,
            "unsupported": self.unsupported, "by_model": self.by_model,
        }


def figures(text: str) -> set[str]:
    """Every number in the text, as digits: "65", "sixty-five" and
    "seventy-five per cent" all count."""

    found = {n.replace(",", "").rstrip(".") for n in NUMBER_RE.findall(text)}
    found = {str(int(n)) if n.isdigit() else re.sub(r"\.0+$", "", n) for n in found}

    for tens, unit, word in WORD_NUMBER_RE.findall(text):

        if tens:
            found.add(str(TENS[tens.lower()] + (int(NUMBER_WORDS[unit.lower()]) if unit else 0)))
        else:
            word = word.lower()
            found.add(NUMBER_WORDS.get(word) or MULTIPLES[word])

    return found


def statements(answer: str) -> list[str]:
    """The answer's own sentences, without quotes, headings and sources."""

    found = []

    for line in answer.splitlines():

        line = line.strip()

        if not line or line.startswith((">", "#", "—", "–")) or re.match(r"^\W*$", line):
            continue

        start = 0
        parts = []

        for match in SENTENCE_RE.finditer(line):

            if SHORT_FORMS.search(line[start:match.start()]) or re.fullmatch(r"\s*\d{1,2}\.", line[start:match.start()]):
                continue

            parts.append(line[start:match.start()])
            start = match.end()

        parts.append(line[start:])
        found += [part.strip() for part in parts if len(normalise(part)) >= 4]

    return found


def plain(statement: str) -> str:
    """Without list numbers, clause numbers and source brackets."""

    text = LIST_NUMBER_RE.sub("", statement)
    text = CITATION_RE.sub(" ", text)
    text = CLAUSE_RE.sub(" ", text)

    return re.sub(r"[*_`]", "", text)


class ClaimCheckService:

    def __init__(self, llm=None):

        self._llm = llm
        self.verifier = VerificationService()

    @property
    def llm(self):

        if self._llm is None:
            from app.services.llm_service import LLMService

            self._llm = LLMService()

        return self._llm

    # -------------------------------------------------------- the free part

    def unsupported(self, claims: list[str], question: str, chunks) -> list[str]:

        read = " ".join(f"{chunk.section_title or ''} {chunk.text}" for chunk in chunks)
        known = figures(read) | figures(question)
        missing = []

        for claim in claims:

            said = figures(plain(claim)) - {"1"}  # "one of", "first": not a figure

            if said - known:
                missing.append(claim)

        return missing

    # -------------------------------------------------------- the model part

    def check(
        self, answer: str, question: str, hits, quotes_ok: bool = True, timer: Timer | None = None,
    ) -> ClaimReport | None:

        mode = str(tuning.get("CLAIM_CHECK")).strip().lower()

        if mode not in ("smart", "always") or not answer.strip() or not hits:
            return None

        chunks = [getattr(hit, "chunk", hit) for hit in hits]
        claims = statements(answer)[:MAX_CLAIMS]

        if not claims:
            return None

        report = ClaimReport(checked=len(claims), unsupported=self.unsupported(claims, question, chunks))

        if mode == "smart" and not report.unsupported and quotes_ok:
            return report

        try:
            result = self.llm.generate_json(
                CHECK_PROMPT.format(
                    question=question,
                    passages=self._passages(chunks),
                    claims="\n".join(f"{n}. {LIST_NUMBER_RE.sub('', c)}" for n, c in enumerate(claims, start=1)),
                ),
                schema=CHECK_SCHEMA, timer=timer, label="check claims",
                budget=settings.CLAIM_CHECK_BUDGET_SECONDS,
            )

        except Exception as error:  # the answer stands as it is
            logger.warning("Claim check skipped: %s", error)
            return report

        report.by_model = True
        self._correct(report, answer, claims, result.get("problems") or [], chunks, question)

        return report

    @staticmethod
    def _passages(chunks) -> str:

        lines = []
        used = 0

        for number, chunk in enumerate(chunks, start=1):

            text = re.sub(r"\s+", " ", chunk.text).strip()
            line = f"[{number}] {chunk.section_title or ''}, p. {chunk.page_start}: {text}"

            if used + len(line) > settings.CLAIM_CHECK_MAX_CHARS:
                break

            lines.append(line)
            used += len(line)

        return "\n\n".join(lines)

    def _correct(self, report, answer, claims, problems, chunks, question) -> None:

        text = answer
        indexed = " ".join(" ".join(normalise(chunk.text)) for chunk in chunks)

        for problem in problems[:4]:

            number = problem.get("statement")
            proof = str(problem.get("proof") or "").strip()
            corrected = str(problem.get("corrected") or "").strip()

            if not isinstance(number, int) or not 1 <= number <= len(claims) or not corrected:
                continue

            claim = claims[number - 1]
            words = normalise(proof)

            # The proof must be there word for word, and must not merely
            # repeat the statement.
            if len(words) < 4 or " ".join(words) not in indexed:
                continue

            if normalise(corrected) == normalise(LIST_NUMBER_RE.sub("", claim)) or text.count(claim) != 1:
                continue

            # No new figure may come in with a correction, and a correction
            # has to change a figure, a name or a condition, not the style.
            said = figures(plain(corrected))

            if said - figures(proof) - figures(question) - figures(plain(claim)):
                continue

            # The wrong part has to clash with the proof itself: every
            # figure taken out is absent from it.
            removed = figures(plain(claim)) - said

            if removed & figures(proof):
                continue

            lead = LIST_NUMBER_RE.match(claim)
            now = (lead.group(0) if lead else "") + corrected
            text = text.replace(claim, now)
            report.corrected.append({"was": claim[:300], "now": now[:300], "proof": proof[:300]})

        if report.corrected:
            report.answer = text
            report.unsupported = self.unsupported(statements(text)[:MAX_CLAIMS], question, chunks)
