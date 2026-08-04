class ContextBuilderService:

    def build_context(
        self,
        chunks,
        max_characters: int = 12000,
    ) -> str:

        context = ""
        current_length = 0

        for chunk, distance in chunks:

            document_name = (
                chunk.document.original_filename
                if chunk.document
                else chunk.document_id
            )

            section = (
                f"Document: {document_name}\n"
                f"Chunk Index: {chunk.chunk_index}\n"
                f"Similarity: {round(1 - float(distance), 4)}\n"
                f"{'-' * 50}\n"
                f"{chunk.text.strip()}\n\n"
            )

            if current_length + len(section) > max_characters:
                break

            context += section
            current_length += len(section)

        return context.rstrip()
