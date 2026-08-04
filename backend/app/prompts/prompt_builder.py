from app.prompts.templates import SYSTEM_PROMPT


class PromptBuilder:

    def build(
        self,
        question: str,
        context: str,
    ) -> str:

        return f"""
{SYSTEM_PROMPT}

================ DOCUMENT CONTEXT ================

{context}

================ USER QUESTION ===================

{question}

================ ANSWER ==========================
"""