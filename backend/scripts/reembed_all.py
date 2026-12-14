"""Re-embed every chunk with the current embedding model.

Run from backend/ after changing EMBEDDING_MODEL_NAME in .env:

    python -m scripts.reembed_all            # same vector size as before
    python -m scripts.reembed_all --rebuild  # new model has a different size

--rebuild resizes the vector column to the new model's dimension (for
example 384 for bge-small, 768 for bge-base, 1024 for bge-m3), re-embeds
everything and rebuilds the search index. Without it, a model with a
different size is refused rather than silently mixing incompatible vectors.
"""

import sys
import time

from app.database.database import SessionLocal
from app.database.vector_schema import column_dimension, create_hnsw_index, rebuild_vector_column
from app.models.chunk import Chunk
from app.models.document import Document  # noqa: F401 — resolves the Chunk.document relationship
from app.services.document_service import passage_text
from app.services.embedding_service import EmbeddingService

PAGE_SIZE = 500


def main():

    rebuild = "--rebuild" in sys.argv[1:]

    embedding_service = EmbeddingService()
    dimension = embedding_service.dimension

    db = SessionLocal()

    try:
        current = column_dimension(db)
        print(f"Model dimension {dimension}; database column dimension {current}")

        if current != dimension:

            if not rebuild:
                sys.exit(
                    "The model's vector size differs from the database column. "
                    "Re-run with --rebuild to resize the column and re-embed everything."
                )

            print(f"Resizing the vector column to {dimension}...")
            rebuild_vector_column(db, dimension)

        total = db.query(Chunk).count()
        processed = 0
        started = time.perf_counter()

        # Keyset pagination: stable even though rows change as we go.
        last_id = ""

        while True:

            chunks = (
                db.query(Chunk)
                .filter(Chunk.id > last_id)
                .order_by(Chunk.id)
                .limit(PAGE_SIZE)
                .all()
            )

            if not chunks:
                break

            embeddings = embedding_service.embed_passages([passage_text(chunk) for chunk in chunks])

            for chunk, embedding in zip(chunks, embeddings):
                chunk.embedding = embedding

            db.commit()

            last_id = chunks[-1].id
            processed += len(chunks)
            print(f"Re-embedded {processed}/{total} chunks ({time.perf_counter() - started:.0f}s)")

        create_hnsw_index(db)
        print("Done.")

    finally:
        db.close()


if __name__ == "__main__":
    main()
