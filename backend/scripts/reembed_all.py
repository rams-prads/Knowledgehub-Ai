"""Re-embed every chunk with the current embedding model.

Run from backend/ after switching embedding models:

    python -m scripts.reembed_all
"""

from app.database.database import SessionLocal
from app.models.chunk import Chunk
from app.models.document import Document  # noqa: F401 — resolves the Chunk.document relationship
from app.services.embedding_service import EmbeddingService

PAGE_SIZE = 500


def main():

    embedding_service = EmbeddingService()

    db = SessionLocal()

    try:
        total = db.query(Chunk).count()
        processed = 0

        while True:

            chunks = (
                db.query(Chunk)
                .order_by(Chunk.id)
                .offset(processed)
                .limit(PAGE_SIZE)
                .all()
            )

            if not chunks:
                break

            embeddings = embedding_service.embed_passages(
                [chunk.text for chunk in chunks]
            )

            for chunk, embedding in zip(chunks, embeddings):
                chunk.embedding = embedding

            db.commit()

            processed += len(chunks)
            print(f"Re-embedded {processed}/{total} chunks")

        print("Done.")

    finally:
        db.close()


if __name__ == "__main__":
    main()
