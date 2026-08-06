from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.schemas.search import SearchRequest
from app.services.chat_service import ChatService

router = APIRouter(
    prefix="/chat",
    tags=["Chat"],
)

chat_service = ChatService()


@router.post("")
def chat(
    request: SearchRequest,
    db: Session = Depends(get_db),
):

    return chat_service.chat(
        question=request.query,
        db=db,
        top_k=request.top_k,
        document_id=request.document_id,
        document_ids=request.document_ids,
    )


@router.post("/stream")
def chat_stream(
    request: SearchRequest,
    db: Session = Depends(get_db),
):

    generator = chat_service.chat_stream(
        question=request.query,
        db=db,
        top_k=request.top_k,
        document_id=request.document_id,
        document_ids=request.document_ids,
    )

    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )