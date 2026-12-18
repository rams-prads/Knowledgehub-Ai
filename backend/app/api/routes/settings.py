"""The admin Settings page: read and change the settings in
app.services.settings_service.FIELDS, and see the users and feedback."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import settings
from app.database.database import get_db
from app.models.chunk import Chunk
from app.models.conversation import Conversation, Message
from app.models.document import Document
from app.models.user import User
from app.services.settings_service import SettingsError, SettingsService

router = APIRouter(prefix="/admin", tags=["Settings"])

service = SettingsService()


class SettingsUpdate(BaseModel):
    values: dict[str, Any]


class SettingsReset(BaseModel):
    keys: list[str] | None = None


@router.get("/settings")
def read_settings(db: Session = Depends(get_db)):

    service.refresh(db, force=True)
    return {"fields": service.describe()}


@router.put("/settings")
def update_settings(
    body: SettingsUpdate,
    db: Session = Depends(get_db),
    admin: User | None = Depends(require_admin),
):
    try:
        fields = service.save(db, body.values, admin.username if admin else None)
    except SettingsError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error

    return {"fields": fields}


@router.post("/settings/reset")
def reset_settings(body: SettingsReset, db: Session = Depends(get_db)):

    return {"fields": service.reset(db, body.keys)}


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    """Counts and the fixed parts of the setup, for the Settings page.
    Model names only; never a key."""

    return {
        "documents": db.query(func.count(Document.id)).scalar() or 0,
        "documents_ready": db.query(func.count(Document.id)).filter(Document.status == "ready").scalar() or 0,
        "sections": db.query(func.count(Chunk.id)).scalar() or 0,
        "conversations": db.query(func.count(Conversation.id)).scalar() or 0,
        "questions": db.query(func.count(Message.id)).filter(Message.role == "user").scalar() or 0,
        "users": db.query(func.count(User.id)).scalar() or 0,
        "models": {
            "gemini": settings.GEMINI_MODEL if settings.GEMINI_API_KEY else None,
            "gemini_lite": ", ".join(settings.gemini_models[1:]) if settings.GEMINI_API_KEY else None,
            "groq": settings.GROQ_MODEL if settings.GROQ_API_KEY else None,
            "embedding": settings.EMBEDDING_MODEL_NAME,
            "reranker": settings.RERANKER_MODEL,
        },
        "auth_enabled": settings.AUTH_ENABLED,
    }
