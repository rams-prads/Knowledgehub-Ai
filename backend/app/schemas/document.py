from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    original_filename: str
    status: str
    error_message: str | None = None
    warnings: str | None = None
    uploaded_at: datetime | None = None
    file_type: str | None = None
    file_size: int | None = None
    page_count: int | None = None
    chunk_count: int | None = None
    # Sections already searchable (less than chunk_count while indexing).
    indexed_count: int | None = None
    # True when the upload matched a document that was already indexed.
    duplicate: bool = False
    # Scanned pages in a PDF and how many OCR has read so far.
    scanned_pages: int | None = None
    pages_read: int | None = None
    # True when another request is still working on this document.
    busy: bool = False


class DocumentRename(BaseModel):
    original_filename: str = Field(min_length=1, max_length=255)


class OutlineEntry(BaseModel):
    section_title: str
    page_start: int | None = None
    page_index: int | None = None
    chunk_index: int


class ChunkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_index: int
    section_title: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    page_index: int | None = None
    text: str


class UploadComplete(BaseModel):
    """Finishes an upload sent in parts (for hosts that cap request size)."""

    filename: str = Field(min_length=1, max_length=255)
    parts: int = Field(ge=1, le=200)
