from sqlalchemy.orm import Session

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

        query_embedding = self.embedding.generate_embedding(
            query
        )

        query_builder = db.query(Chunk)
        query_builder = query_builder.filter(
            Chunk.embedding.isnot(None)
        )
        if document_id:

            query_builder = query_builder.filter(
                Chunk.document_id == document_id
            )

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

        return results