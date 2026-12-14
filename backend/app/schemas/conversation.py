from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    mode: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    mode: str | None = None
    sources: list[dict[str, Any]] | None = None
    verification: dict[str, Any] | None = None
    query: dict[str, Any] | None = None
    confidence: dict[str, Any] | None = None
    rating: int | None = None
    feedback: str | None = None
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[MessageResponse] = Field(default_factory=list)


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class FeedbackRequest(BaseModel):
    # 1 helpful, -1 not helpful, 0 clears the rating.
    rating: Literal[-1, 0, 1]
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackSummary(BaseModel):
    helpful: int
    not_helpful: int
    recent_not_helpful: list[dict[str, Any]]
