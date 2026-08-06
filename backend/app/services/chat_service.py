import json

from sqlalchemy.orm import Session

from app.services.retrieval_service import RetrievalService
from app.services.context_builder_service import ContextBuilderService
from app.services.llm_service import LLMService
from app.prompts.prompt_builder import PromptBuilder

NO_CONTEXT_ANSWER = (
    "I couldn't find any relevant information in the uploaded documents."
)


def sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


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
                "answer": NO_CONTEXT_ANSWER,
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
            "sources": self._build_sources(chunks),
        }

    def chat_stream(
        self,
        question: str,
        db: Session,
        top_k: int = 5,
        document_id: str | None = None,
        document_ids: list[str] | None = None,
    ):
        """Streaming variant. Retrieval, context, and sources are built
        eagerly while the request's DB session is alive; the returned
        generator only talks to Gemini."""

        chunks = self.retrieval.retrieve_chunks(
            query=question,
            db=db,
            top_k=top_k,
            document_id=document_id,
            document_ids=document_ids,
        )

        sources = self._build_sources(chunks)

        prompt = None

        if chunks:

            context = self.context_builder.build_context(chunks=chunks)

            prompt = self.prompt_builder.build(
                question=question,
                context=context,
            )

        def event_stream():

            yield sse_event("sources", {"sources": sources})

            try:
                if prompt is None:
                    yield sse_event("delta", {"text": NO_CONTEXT_ANSWER})

                else:
                    for text in self.llm.generate_answer_stream(prompt):
                        yield sse_event("delta", {"text": text})

                yield sse_event("done", {"finish_reason": "stop"})

            except Exception as error:
                yield sse_event("error", {"message": str(error)})

        return event_stream()

    def _build_sources(self, chunks):

        return [
            {
                "document_id": chunk.document_id,
                "filename": (
                    chunk.document.original_filename
                    if chunk.document
                    else chunk.document_id
                ),
                "chunk_index": chunk.chunk_index,
                "similarity": round(1 - float(distance), 4),
                "section_title": chunk.section_title,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
            }
            for chunk, distance in chunks
        ]
