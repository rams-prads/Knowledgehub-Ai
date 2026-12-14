from sqlalchemy import Column, String, DateTime, Integer, Text
from datetime import datetime
from sqlalchemy.orm import relationship
from app.database.database import Base


class Document(Base):
    __tablename__ = "documents"

    id = Column(String, primary_key=True)

    original_filename = Column(String, nullable=False)

    stored_filename = Column(String, nullable=False)

    file_path = Column(String, nullable=False)

    status = Column(String, nullable=False)

    error_message = Column(Text, nullable=True)

    # sha256 of the file, to spot the same file uploaded twice.
    content_hash = Column(String(64), nullable=True)

    file_size = Column(Integer, nullable=True)

    file_type = Column(String(10), nullable=True)

    page_count = Column(Integer, nullable=True)

    # Non-fatal problems found while indexing (e.g. scanned pages).
    warnings = Column(Text, nullable=True)

    # Last sign of life from the request indexing this document, so a
    # second request does not start reading the same scan at once.
    heartbeat_at = Column(DateTime, nullable=True)

    # Scanned pages in the file, and how many are read so far.
    scanned_pages = Column(Integer, nullable=True)
    pages_read = Column(Integer, nullable=True)

    uploaded_at = Column(
        DateTime,
        default=datetime.utcnow,
    )
    chunks = relationship("Chunk",
    back_populates="document",
    cascade="all, delete-orphan")
