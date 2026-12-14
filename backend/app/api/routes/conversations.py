from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import current_user_id, require_admin
from app.database.database import get_db
from app.schemas.conversation import (
    ConversationDetail,
    ConversationRename,
    ConversationSummary,
    FeedbackRequest,
    FeedbackSummary,
    MessageResponse,
)
from app.services.conversation_service import ConversationService

router = APIRouter(tags=["Conversations"])

service = ConversationService()


def get_conversation_or_404(conversation_id, db, user_id):

    conversation = service.get(db, conversation_id, user_id)

    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    return conversation


@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(
    q: str | None = Query(default=None, max_length=200, description="Search titles and messages"),
    db: Session = Depends(get_db),
    user_id: str | None = Depends(current_user_id),
):
    return service.list_conversations(db, user_id, search=q)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
    user_id: str | None = Depends(current_user_id),
):
    conversation = get_conversation_or_404(conversation_id, db, user_id)
    conversation.message_count = len(conversation.messages)
    return conversation


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
def rename_conversation(
    conversation_id: str,
    body: ConversationRename,
    db: Session = Depends(get_db),
    user_id: str | None = Depends(current_user_id),
):
    conversation = service.rename(db, get_conversation_or_404(conversation_id, db, user_id), body.title)
    conversation.message_count = len(conversation.messages)
    return conversation


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
    user_id: str | None = Depends(current_user_id),
):
    service.delete(db, get_conversation_or_404(conversation_id, db, user_id))
    return Response(status_code=204)


def safe_filename(title: str) -> str:

    cleaned = "".join(c if c.isalnum() or c in " -_" else "_" for c in title).strip()
    return (cleaned or "conversation")[:60]


@router.get("/conversations/{conversation_id}/export")
def export_conversation(
    conversation_id: str,
    format: str = Query(default="md", pattern="^(md|docx)$"),
    db: Session = Depends(get_db),
    user_id: str | None = Depends(current_user_id),
):
    conversation = get_conversation_or_404(conversation_id, db, user_id)
    name = safe_filename(conversation.title)

    if format == "docx":
        return Response(
            content=service.export_docx(conversation),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{name}.docx"'},
        )

    return Response(
        content=service.export_markdown(conversation),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.md"'},
    )


@router.post("/messages/{message_id}/feedback", response_model=MessageResponse)
def give_feedback(
    message_id: str,
    body: FeedbackRequest,
    db: Session = Depends(get_db),
    user_id: str | None = Depends(current_user_id),
):
    message = service.set_feedback(db, message_id, body.rating, body.comment, user_id)

    if message is None:
        raise HTTPException(status_code=404, detail="Answer not found")

    return message


@router.get("/feedback", response_model=FeedbackSummary, dependencies=[Depends(require_admin)])
def feedback_summary(db: Session = Depends(get_db)):
    """Ratings overview: the answers marked not helpful are the best
    candidates for new evaluation questions."""

    return service.feedback_summary(db)
