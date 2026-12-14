from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.schemas.search import ChatRequest, SearchRequest
from app.services.chat_service import ChatService, build_sources
from app.services.query_service import QueryService
from app.services.retrieval_service import RetrievalService

router = APIRouter(
    prefix="/search",
    tags=["Search"]
)

query_service = QueryService()
retrieval_service = RetrievalService()


@router.post("")
def search(
    request: SearchRequest,
    db: Session = Depends(get_db),
):
    """Retrieval only, no answer: the same query understanding, hybrid
    search and reranking chat uses. Ranked hits come first, then their
    neighbouring chunks (is_neighbor = true)."""

    history = ChatService.history_turns(ChatRequest(**request.model_dump()))

    plan = query_service.plan(request.query, history)

    result = retrieval_service.retrieve(
        plan,
        db,
        top_k=request.top_k,
        document_id=request.document_id,
        document_ids=request.document_ids,
    )

    return build_sources(result.hits)
