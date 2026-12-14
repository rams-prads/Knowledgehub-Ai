from typing import Literal

from pydantic import BaseModel, Field


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20000)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    document_id: str | None = None
    document_ids: list[str] | None = None
    # Earlier turns, oldest first, so follow-up questions make sense.
    history: list[HistoryMessage] = Field(default_factory=list, max_length=50)


class ChatRequest(SearchRequest):
    # "dispute" gathers every relevant provision, ranks them by authority
    # and sets out conflicts and both sides.
    mode: Literal["answer", "dispute"] = "answer"
    # Saves the exchange to this conversation (created when missing).
    conversation_id: str | None = None
