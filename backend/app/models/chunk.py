from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Text, Index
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
    embedding = Column(
    Vector(384),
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