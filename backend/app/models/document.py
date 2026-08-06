from sqlalchemy import Column, String, DateTime, Text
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

    uploaded_at = Column(
        DateTime,
        default=datetime.utcnow,
    )
    chunks = relationship("Chunk",
    back_populates="document",
    cascade="all, delete-orphan")
