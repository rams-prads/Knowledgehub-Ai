"""Everything the app needs to open, in one request.

On a serverless host every request that arrives while no copy of the
server is free wakes a new copy, and each wake-up takes several seconds.
Opening the app used to send five requests at once (session, health, info,
documents, chats), so after the site sat idle each of them woke its own
copy and the chat list stayed empty until its copy was up. One request
wakes one copy, and the page fills in all at once.
"""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.routes.auth import renew_session
from app.api.routes.document import with_chunk_counts
from app.api.routes.health import info
from app.core.config import settings
from app.database.database import get_db
from app.models.document import Document
from app.models.user import User
from app.schemas.auth import UserResponse
from app.schemas.conversation import ConversationSummary
from app.schemas.document import DocumentResponse
from app.services.conversation_service import ConversationService

router = APIRouter(tags=["Start-up"])

conversations = ConversationService()


@router.get("/bootstrap")
def bootstrap(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User | None = Depends(current_user),
):
    """Session, server info and, for a signed-in user, their chats and
    the library. Lists are null when nobody is signed in."""

    renew_session(request, response, user)

    signed_in = user is not None or not settings.AUTH_ENABLED
    user_id = user.id if user is not None else None

    body = {
        "session": {
            "auth_enabled": settings.AUTH_ENABLED,
            "user": UserResponse.model_validate(user).model_dump(mode="json") if user else None,
        },
        "info": info(),
        "conversations": None,
        "documents": None,
    }

    if signed_in:
        body["conversations"] = [
            ConversationSummary.model_validate(item).model_dump(mode="json")
            for item in conversations.list_conversations(db, user_id)
        ]
        documents = db.query(Document).order_by(Document.uploaded_at.desc()).all()
        body["documents"] = [
            DocumentResponse.model_validate(item).model_dump(mode="json")
            for item in with_chunk_counts(documents, db)
        ]

    return body
