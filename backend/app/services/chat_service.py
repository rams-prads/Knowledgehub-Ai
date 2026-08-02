from sqlalchemy.orm import Session

from app.services.retrieval_service import RetrievalService
from app.services.context_builder_service import ContextBuilderService
from app.services.llm_service import LLMService


class ChatService:

    def __init__(self):

        self.retrieval = RetrievalService()
        self.context_builder = ContextBuilderService()
        self.llm = LLMService()

    def chat(
        self,
        question: str,
        db: Session,
        top_k: int = 5,
        document_id: str | None = None,
    ):

        # Step 1: Retrieve relevant chunks
        chunks = self.retrieval.retrieve_chunks(
            query=question,
            db=db,
            top_k=top_k,
            document_id=document_id,
        )

        # Step 2: Build prompt
        prompt = self.context_builder.build_context(
            chunks=chunks,
            question=question,
        )

        # Step 3: Generate answer
        answer = self.llm.generate_answer(
            prompt
        )

        return {
            "answer": answer,
            "sources": [
                {
                    "document_id": chunk.document_id,
                    "chunk_index": chunk.chunk_index,
                    "similarity": round(1 - float(distance), 4),
                }
                for chunk, distance in chunks
            ]
        }