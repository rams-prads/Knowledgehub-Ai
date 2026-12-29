"""Choose the passages that answer the question, by reading them.

The first-stage search is good at gathering candidates and poor at telling
two near-identical clauses apart, or a rule for staff from a rule for
students. A small language model reads all the candidates with the
question, names the ones that answer it, and says plainly when none does,
with other words to search for.

It replaces the small cross-encoder reranker, which ranked the right
clause out of sight on real questions. The reranker is still used when the
model cannot be reached.
"""

import re
from dataclasses import dataclass, field

from app.core.config import settings
from app.core.timing import Timer

PICK_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["answered", "partly", "not_found"]},
        "picks": {"type": "array", "items": {"type": "integer"}},
        "search_again": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "picks", "search_again"],
}

PICK_PROMPT = """You choose which passages of a university's rule documents should be read
to answer a question. You do not answer it.

QUESTION: {question}
{asked}{notes}
PASSAGES (number, then document heading and page, then text):

{passages}

Return JSON with:
- picks: the numbers of the passages that state the answer or a part of it,
  most useful first, at most {limit}. Read each passage to its end: the
  sentence that answers may be its last. Judge by what a passage says, not
  by shared words.
  * Mind who a rule is for. A question about students is not answered by a
    rule for employees or teachers, and the other way round. If the
    question does not say who (students or staff, permanent or contract
    teachers), pick the main rule for each group. Research scholars,
    Ph.D. candidates, residents and trainees on a course ARE students: a
    rule for them answers a question about "a student", at least partly.
  * Many ordinances repeat the same clause for different programmes; the
    list of instruments above says which. If the question names a
    programme, pick the ordinance that covers it, never one for another
    programme. An ordinance for all Bachelor's and Master's degrees covers
    every degree without an ordinance of its own. If the question
    names none, pick the general ordinances (all Bachelor's and Master's
    degrees) first, then one or two that differ. B.Tech, BBA, BCA, MBA, MCA
    and most other degrees run by semester, so where the same rule stands in
    a semester-system and an annual-system ordinance, pick the semester one
    first and then the annual one.
  * A question can have the rule wrong ("why is 60% allowed" where the rule
    says 75%). The passage with the real rule on that point answers it.
  * If the only rules on the point are for particular programmes or groups
    that the question could mean, pick those; the verdict is then "partly".
  * Leave out passages that only mention the topic.
- verdict: "answered" if the picks state the answer; "partly" if they
  answer some of it, or answer it for some of the people it could mean;
  "not_found" only if no passage has a rule on the point for any of them
  ("a student" can be an undergraduate, a postgraduate, a research scholar
  or a resident).
- search_again: if the verdict is not "answered", up to 3 other short
  phrases, in the formal words such documents use, that the missing rule
  might be written in. Otherwise empty.
"""


@dataclass
class Picked:
    verdict: str
    picks: list[int] = field(default_factory=list)  # positions in the list given
    search_again: list[str] = field(default_factory=list)


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def passage_line(number: int, chunk) -> str:

    title = chunk.section_title or (chunk.document.original_filename if chunk.document else "")
    page = f", p. {chunk.page_start}" if chunk.page_start is not None else ""
    text = squash(chunk.text)

    if chunk.section_title and text.startswith(chunk.section_title):
        text = text[len(chunk.section_title):].lstrip()

    return f"[{number}] {title}{page}\n{text[:settings.PICKER_PASSAGE_CHARS]}"


class PassagePicker:

    def __init__(self, llm=None):

        self._llm = llm

    @property
    def llm(self):

        if self._llm is None:
            from app.services.llm_service import LLMService

            self._llm = LLMService()

        return self._llm

    def pick(self, plan, chunks: list, limit: int, timer: Timer | None = None, notes: str = "") -> Picked:
        """notes says what each instrument in the passages is and who it
        covers. Raises when no model could be reached; the caller then falls
        back on the reranker."""

        asked = (
            f"(as the person typed it: {plan.original})\n"
            if plan.original.strip().lower() != plan.standalone.strip().lower() else ""
        )
        result = self.llm.generate_json(
            PICK_PROMPT.format(
                question=plan.standalone,
                asked=asked,
                notes=f"\nINSTRUMENTS THE PASSAGES COME FROM:\n{notes}\n" if notes else "",
                passages="\n\n".join(passage_line(n, chunk) for n, chunk in enumerate(chunks, start=1)),
                limit=limit,
            ),
            schema=PICK_SCHEMA,
            timer=timer,
            label="pick passages",
        )

        picks = []

        for number in result.get("picks") or []:

            if isinstance(number, int) and 1 <= number <= len(chunks) and number - 1 not in picks:
                picks.append(number - 1)

        verdict = result.get("verdict")

        if verdict not in ("answered", "partly", "not_found"):
            verdict = "answered" if picks else "not_found"

        # "Found, but nothing picked" is not usable; "nothing found, but
        # here are some" means they come close.
        if not picks:
            verdict = "not_found"
        elif verdict == "not_found":
            verdict = "partly"

        again = [
            q.strip() for q in result.get("search_again") or [] if isinstance(q, str) and q.strip()
        ][:3]

        return Picked(verdict, picks[:limit], again)
