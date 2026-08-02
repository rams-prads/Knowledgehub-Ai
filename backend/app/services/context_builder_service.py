class ContextBuilderService:

    def build_context(
        self,
        chunks,
        max_characters: int = 12000,
    ) -> str:

        context = ""

        current_length = 0

        for chunk in chunks:

            section = (
                f"Document ID: {chunk.document_id}\n"
                f"Chunk Index: {chunk.chunk_index}\n"
                f"{'-' * 50}\n"
                f"{chunk.text.strip()}\n\n"
            )

            if current_length + len(section) > max_characters:
                break

            context += section

            current_length += len(section)

        return context

    def build_prompt(
        self,
        question: str,
        context: str,
    ) -> str:

        prompt = f"""
    You are an AI assistant.

    Answer ONLY using the provided context.

    If the answer cannot be found in the context,
    say that the information is not available.

    -------------------------
    Context
    -------------------------

    {context}

    -------------------------
    Question
    -------------------------

    {question}

    -------------------------
    Answer
    -------------------------
    """

        return prompt