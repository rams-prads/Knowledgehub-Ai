from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Text, Index, Computed
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import relationship
from datetime import datetime
from pgvector.sqlalchemy import Vector
from app.database.database import Base

class Chunk(Base):
    __tablename__ = "chunks"
    id = Column(
    String,
    primary_key=True
    )
    document_id = Column(
    String,
    ForeignKey("documents.id"),
    nullable=False
    )
    chunk_index = Column(
    Integer,
    nullable=False
    )
    text = Column(
    Text,
    nullable=False
    )
    # Dimension comes from the embedding model and lives in the database
    # (see app/database/vector_schema.py and scripts/reembed_all.py).
    embedding = Column(
    Vector(),
    nullable=True,
    )
    section_title = Column(
    String(300),
    nullable=True,
    )
    page_start = Column(
    Integer,
    nullable=True,
    )
    page_end = Column(
    Integer,
    nullable=True,
    )
    page_index = Column(
    Integer,
    nullable=True,
    )
    text_search = Column(
    TSVECTOR,
    Computed("to_tsvector('english', text)", persisted=True),
    nullable=True,
    )
    created_at = Column(
    DateTime,
    default=datetime.utcnow
    )
    document = relationship(
    "Document",
    back_populates="chunks"   
    )
    __table_args__ = (
        Index(
            "idx_chunk_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={
                "m": 16,
                "ef_construction": 64,
            },
            postgresql_ops={
                "embedding": "vector_cosine_ops",
            },
        ),
    )