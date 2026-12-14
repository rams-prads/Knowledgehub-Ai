from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import current_user_id
from app.database.database import get_db
from app.providers.gemini_provider import LLMNotConfiguredError, LLMUnavailableError
from app.schemas.search import ChatRequest
from app.services.chat_service import ChatService

router = APIRouter(
    prefix="/chat",
    tags=["Chat"],
)

chat_service = ChatService()


@router.post("")
def chat(
    request: ChatRequest,
    db: Session = Depends(get_db),
    user_id: str | None = Depends(current_user_id),
):

    try:
        return chat_service.chat(request, db, user_id)

    except (LLMNotConfiguredError, LLMUnavailableError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/stream")
def chat_stream(
    request: ChatRequest,
    user_id: str | None = Depends(current_user_id),
):

    return StreamingResponse(
        chat_service.chat_stream(request, user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
