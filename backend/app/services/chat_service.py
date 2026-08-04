from sqlalchemy.orm import Session

from app.services.retrieval_service import RetrievalService
from app.services.context_builder_service import ContextBuilderService
from app.services.llm_service import LLMService
from app.prompts.prompt_builder import PromptBuilder


class ChatService:

    def __init__(self):

        self.retrieval = RetrievalService()
        self.context_builder = ContextBuilderService()
        self.llm = LLMService()
        self.prompt_builder = PromptBuilder()

    def chat(
        self,
        question: str,
        db: Session,
        top_k: int = 5,
        document_id: str | None = None,
        document_ids: list[str] | None = None,
    ):

        # Step 1: Retrieve relevant chunks
        chunks = self.retrieval.retrieve_chunks(
            query=question,
            db=db,
            top_k=top_k,
            document_id=document_id,
            document_ids=document_ids,
        )
        if not chunks:
            return {
                "answer": (
                    "I couldn't find any relevant information "
                    "in the uploaded documents."
                ),
                "sources": [],
            }

        # Step 2: Build prompt
        context = self.context_builder.build_context(
            chunks=chunks,
        )

        prompt = self.prompt_builder.build(
            question=question,
            context=context,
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
                    "filename": (
                        chunk.document.original_filename
                        if chunk.document
                        else chunk.document_id
                    ),
                    "chunk_index": chunk.chunk_index,
                    "similarity": round(1 - float(distance), 4),
                }
                for chunk, distance in chunks
            ]
        }
