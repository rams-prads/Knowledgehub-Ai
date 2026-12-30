import re

from app.prompts.templates import (
    CONVERSATION_RULES,
    DISPUTE_INSTRUCTIONS,
    OVERVIEW_INSTRUCTIONS,
    REGISTER_INSTRUCTIONS,
    SYSTEM_PROMPT,
)


DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
# Common Hindi words in English letters; two of them make it Hinglish.
HINGLISH_RE = re.compile(
    r"\b(kya|hai|hain|ke|ki|ka|ko|mein|kitn[aei]|kaun|kaise|kab|kyu|kyun|chahiye|sakt[aei]|milt[aei]|milega|milegi|"
    r"hota|hoti|hote|nahi|nahin|liye|agar|toh|karna|karne|kar|gaye?|saal|baar|wala|wale|mera|meri|mujhe)\b",
    re.IGNORECASE,
)


def answer_language(question: str) -> str:
    """The language to answer in, or "" for English. The smaller models
    forget the rule in the system prompt, so it is repeated beside the
    question."""

    if DEVANAGARI_RE.search(question):
        return "simple Hindi in Devanagari script"

    if len({word.lower() for word in HINGLISH_RE.findall(question)}) >= 2:
        return "simple Hinglish (Hindi in English letters)"

    return ""


class PromptBuilder:
    """Builds the two halves Gemini receives: a system instruction (the
    rules, sent as a real system prompt) and the user turn (the retrieved
    context plus the question)."""

    def system_prompt(self, mode: str = "answer", has_history: bool = False, kind: str = "rule") -> str:

        system = SYSTEM_PROMPT.strip()

        if has_history:
            system += "\n" + CONVERSATION_RULES

        if kind == "overview":
            system += "\n" + OVERVIEW_INSTRUCTIONS

        elif kind == "list":
            system += "\n" + REGISTER_INSTRUCTIONS

        elif mode == "dispute":
            system += "\n" + DISPUTE_INSTRUCTIONS

        return system

    def user_prompt(
        self,
        question: str,
        context: str,
        standalone_question: str | None = None,
        notes: str = "",
        dispute: bool = False,
    ) -> str:
        """notes says what the instruments in the context are."""

        about = f"ABOUT THESE INSTRUMENTS\n{notes}\n\n" if notes else ""

        prompt = f"""{about}================ DOCUMENT CONTEXT ================

{context}

================ USER QUESTION ===================

{question}
"""

        # A follow-up such as "and for PhD students?" was rewritten into a
        # full question for search; tell the model what it was read as.
        if standalone_question and standalone_question.strip() != question.strip():
            prompt += f"\n(Read in context, the question is: {standalone_question})\n"

        if dispute:
            prompt += '\n(Dispute analysis: start with "### Issue" and give the verdict only in the conclusion.)\n'

        language = answer_language(question)

        if language:
            prompt += f"\n(Answer in {language}. Keep quotes, clause names and citations as in the documents.)\n"

        return prompt

    def build(self, question: str, context: str) -> str:
        """Single-string form, kept for scripts that call it directly."""

        return f"{self.system_prompt()}\n\n{self.user_prompt(question, context)}"
