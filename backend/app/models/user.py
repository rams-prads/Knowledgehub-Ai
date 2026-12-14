from datetime import datetime

from sqlalchemy import Column, DateTime, String

from app.database.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True)

    username = Column(String(80), nullable=False, unique=True)

    display_name = Column(String(120), nullable=True)

    # scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>
    password_hash = Column(String(300), nullable=False)

    # "admin" manages documents and users; "viewer" asks questions.
    role = Column(String(20), nullable=False, default="viewer")

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    last_login_at = Column(DateTime, nullable=True)
