from datetime import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text

from app.database.database import Base


class PageText(Base):
    """The text read from one scanned page (OCR).

    Reading a scan takes seconds per page, so a long scan is read over
    several requests (serverless hosts stop each request after a few
    minutes). Every page is saved here as soon as it is read, so the next
    request carries on from the first page not yet read, and re-indexing
    the document (for example after a chunking change) does not read the
    pages again.
    """

    __tablename__ = "page_texts"

    document_id = Column(
        String, ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )

    # 1-based physical page.
    page_index = Column(Integer, primary_key=True)

    text = Column(Text, nullable=False)

    # "gemini" or "tesseract".
    engine = Column(String(20), nullable=False)

    model = Column(String(80), nullable=True)

    # Share of words on which the two readers agree (None: not compared).
    agreement = Column(Float, nullable=True)

    # Why the page may need a look, shown in the document's warnings.
    note = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
