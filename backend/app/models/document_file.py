from sqlalchemy import Column, ForeignKey, LargeBinary, String

from app.database.database import Base


class DocumentFile(Base):
    """A copy of an uploaded file kept in the database.

    Used when STORE_FILES_IN_DB is on, for free hosts whose disk is wiped
    on every restart (Hugging Face Spaces, Render): the search index lives
    in Postgres anyway, and with this the original file does too, so the
    source viewer and re-indexing keep working after a restart.
    """

    __tablename__ = "document_files"

    document_id = Column(
        String,
        ForeignKey("documents.id", ondelete="CASCADE"),
        primary_key=True,
    )

    data = Column(LargeBinary, nullable=False)
