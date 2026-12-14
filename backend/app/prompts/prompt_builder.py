from app.prompts.templates import (
    CONVERSATION_RULES,
    DISPUTE_INSTRUCTIONS,
    SYSTEM_PROMPT,
)


class PromptBuilder:
    """Builds the two halves Gemini receives: a system instruction (the
    rules, sent as a real system prompt) and the user turn (the retrieved
    context plus the question)."""

    def system_prompt(self, mode: str = "answer", has_history: bool = False) -> str:

        system = SYSTEM_PROMPT.strip()

        if has_history:
            system += "\n" + CONVERSATION_RULES

        if mode == "dispute":
            system += "\n" + DISPUTE_INSTRUCTIONS

        return system

    def user_prompt(
        self,
        question: str,
        context: str,
        standalone_question: str | None = None,
    ) -> str:

        prompt = f"""================ DOCUMENT CONTEXT ================

{context}

================ USER QUESTION ===================

{question}
"""

        # A follow-up such as "and for PhD students?" was rewritten into a
        # full question for search; tell the model what it was read as.
        if standalone_question and standalone_question.strip() != question.strip():
            prompt += f"\n(Read in context, the question is: {standalone_question})\n"

        return prompt

    def build(self, question: str, context: str) -> str:
        """Single-string form, kept for scripts that call it directly."""

        return f"{self.system_prompt()}\n\n{self.user_prompt(question, context)}"
