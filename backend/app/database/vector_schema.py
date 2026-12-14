"""Keep the database's vector column in step with the embedding model."""

from sqlalchemy import text

HNSW_INDEX = "idx_chunk_embedding_hnsw"


def column_dimension(db) -> int | None:
    """Dimension declared on chunks.embedding, or None if undeclared."""

    value = db.execute(
        text(
            "SELECT atttypmod FROM pg_attribute "
            "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
        )
    ).scalar()

    return value if value and value > 0 else None


def rebuild_vector_column(db, dimension: int) -> None:
    """Resize chunks.embedding to `dimension`, clearing every vector.

    The HNSW index is dropped first (it is tied to the old dimension) and
    recreated afterwards. Every chunk must then be re-embedded.
    """

    db.execute(text(f"DROP INDEX IF EXISTS {HNSW_INDEX}"))
    db.execute(
        text(f"ALTER TABLE chunks ALTER COLUMN embedding TYPE vector({int(dimension)}) USING NULL")
    )
    db.commit()


def create_hnsw_index(db) -> None:

    db.execute(
        text(
            f"CREATE INDEX IF NOT EXISTS {HNSW_INDEX} ON chunks "
            "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )
    )
    db.commit()
