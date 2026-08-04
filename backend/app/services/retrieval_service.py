from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chunk import Chunk
from app.services.embedding_service import EmbeddingService


class RetrievalService:

    def __init__(self):

        self.embedding = EmbeddingService()

    def retrieve_chunks(
        self,
        query: str,
        db: Session,
        top_k: int = 5,
        document_id: str | None = None,
    ):

        # Generate embedding for the user's question
        query_embedding = self.embedding.generate_embedding(query)

        # Build the vector search query
        query_builder = db.query(Chunk)

        query_builder = query_builder.filter(
            Chunk.embedding.isnot(None)
        )

        if document_id:

            query_builder = query_builder.filter(
                Chunk.document_id == document_id
            )

        # Perform vector search
        results = (
            query_builder
            .add_columns(
                Chunk.embedding.cosine_distance(query_embedding).label("distance")
            )
            .order_by(
                Chunk.embedding.cosine_distance(query_embedding)
            )
            .limit(top_k)
            .all()
        )

        # Nothing found
        if not results:
            return []

        expanded_results = []
        seen = set()

        # Expand every retrieved chunk with its neighbours
        for chunk, distance in results:

            neighbours = (
                db.query(Chunk)
                .filter(
                    Chunk.document_id == chunk.document_id,
                    Chunk.chunk_index >= (
                        chunk.chunk_index - settings.NEIGHBOR_CHUNKS
                    ),
                    Chunk.chunk_index <= (
                        chunk.chunk_index + settings.NEIGHBOR_CHUNKS
                    ),
                )
                .order_by(
                    Chunk.chunk_index
                )
                .all()
            )

            for neighbour in neighbours:

                key = (
                    neighbour.document_id,
                    neighbour.chunk_index,
                )

                if key in seen:
                    continue

                seen.add(key)

                expanded_results.append(
                    (
                        neighbour,
                        distance,
                    )
                )

        return expanded_results
