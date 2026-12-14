from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.chunk import Chunk

class ChunkService:

    def create_chunks(
        self,
        document_id: str,
        chunks: list,
        db: Session,
    ):
        chunk_records = []

        for chunk in chunks:

            chunk_records.append(
                Chunk(
                    id=f"chunk_{uuid4().hex}",
                    document_id=document_id,
                    chunk_index=chunk["chunk_index"],
                    text=chunk["text"],
                    section_title=chunk.get("section_title"),
                    page_start=chunk.get("page_start"),
                    page_end=chunk.get("page_end"),
                    page_index=chunk.get("page_index"),
                )
            )

        db.add_all(chunk_records)
        db.commit()
        return chunk_records
    