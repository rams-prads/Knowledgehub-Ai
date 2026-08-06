"""Wipe all ingested data: every document/chunk row and every uploaded file.

Run from backend/:

    python -m scripts.reset_data          # dry run, shows what would go
    python -m scripts.reset_data --yes    # actually delete

Schema, indexes, the pgvector extension and alembic_version are untouched.
This is not recoverable.
"""

import sys
from pathlib import Path

from sqlalchemy import text

from app.database.database import SessionLocal
from app.models.chunk import Chunk
from app.models.document import Document  # noqa: F401 — resolves the Chunk.document relationship

UPLOAD_DIR = Path("uploads")  # same relative path StorageService uses


def main():

    confirmed = "--yes" in sys.argv[1:]

    db = SessionLocal()

    try:
        documents = db.query(Document).count()
        chunks = db.query(Chunk).count()

        files = [path for path in UPLOAD_DIR.iterdir() if path.is_file()] if UPLOAD_DIR.exists() else []
        total_bytes = sum(path.stat().st_size for path in files)

        print(f"{documents} documents, {chunks} chunks in the database")
        print(f"{len(files)} files ({total_bytes / 1_000_000:.1f} MB) in {UPLOAD_DIR}/")

        if not confirmed:
            print("\nNothing deleted. Re-run with --yes to confirm.")
            sys.exit(1)

        db.execute(text("TRUNCATE TABLE chunks, documents CASCADE"))
        db.commit()

        for path in files:
            path.unlink()

        print(f"\nDeleted {len(files)} files, freed {total_bytes / 1_000_000:.1f} MB")
        print(
            f"Remaining: {db.query(Document).count()} documents, "
            f"{db.query(Chunk).count()} chunks"
        )

    finally:
        db.close()


if __name__ == "__main__":
    main()
