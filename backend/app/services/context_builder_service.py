class ContextBuilderService:

    def build_context(
        self,
        chunks,
        question: str,
        max_characters: int = 12000,
    ) -> str:

        context = ""

        current_length = 0

        header = (
            "You are KnowledgeHub AI.\n\n"
            "Use ONLY the provided context to answer the user's question.\n"
            "If the answer is not contained in the context, say so clearly.\n"
            "Do not invent information.\n\n"
        )

        context += header

        context += "=" * 60 + "\n"
        context += "DOCUMENT CONTEXT\n"
        context += "=" * 60 + "\n\n"

        current_length = len(context)

        for chunk, similarity in chunks:

            section = (
                f"Document ID: {chunk.document_id}\n"
                f"Chunk Index: {chunk.chunk_index}\n"
                f"Similarity: {round(1 - float(similarity),4)}\n"
                f"{'-'*50}\n"
                f"{chunk.text.strip()}\n\n"
            )

            if current_length + len(section) > max_characters:
                break

            context += section
            current_length += len(section)

        context += "=" * 60 + "\n"

        context += f"QUESTION:\n{question}\n\n"

        context += "ANSWER:\n"

        return context