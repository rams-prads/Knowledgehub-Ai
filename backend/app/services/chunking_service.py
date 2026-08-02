class ChunkingService:

    def chunk_text(
        self,
        text: str,
        chunk_size: int = 1000,
        chunk_overlap: int = 200,
        min_chunk_size: int = 200,
    ):
        chunks = []

        start = 0
        chunk_index = 0

        while start < len(text):

            end = start + chunk_size

            chunk = text[start:end]

            chunks.append(
                {
                    "chunk_index": chunk_index,
                    "text": chunk,
                }
            )

            start += chunk_size - chunk_overlap
            chunk_index += 1

        if len(chunks) > 1:

            last_chunk = chunks[-1]

            if len(last_chunk["text"]) < min_chunk_size:

                previous_chunk = chunks[-2]

                previous_chunk["text"] += " " + last_chunk["text"]

                chunks.pop()

        return chunks