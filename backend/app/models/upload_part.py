from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, LargeBinary, String

from app.database.database import Base


class UploadPart(Base):
    """One piece of a file sent in parts.

    Serverless hosts cap a request body at about 4.5 MB, so the browser
    sends a bigger file in pieces. Each piece may reach a different
    instance, so the pieces wait here until the last one arrives and the
    file is put back together. Rows are deleted as soon as that happens.
    """

    __tablename__ = "upload_parts"

    upload_id = Column(String(64), primary_key=True)

    part_index = Column(Integer, primary_key=True)

    data = Column(LargeBinary, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
