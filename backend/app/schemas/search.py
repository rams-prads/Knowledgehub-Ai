from pydantic import BaseModel


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5
    document_id: str | None = None
    document_ids: list[str] | None = None
