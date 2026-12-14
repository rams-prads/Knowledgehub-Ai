from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.database.database import Base


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(String, primary_key=True)

    title = Column(String(200), nullable=False)

    # The mode of the latest question ("answer" or "dispute").
    mode = Column(String(20), nullable=False, default="answer")

    # Owner when login is on; NULL in single-user mode.
    user_id = Column(String, nullable=True, index=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    messages = relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.position",
    )


class Message(Base):
    __tablename__ = "messages"

    id = Column(String, primary_key=True)

    conversation_id = Column(
        String,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Order within the conversation.
    position = Column(Integer, nullable=False)

    role = Column(String(20), nullable=False)

    content = Column(Text, nullable=False)

    mode = Column(String(20), nullable=True)

    # Assistant messages only.
    sources = Column(JSONB, nullable=True)
    verification = Column(JSONB, nullable=True)
    query = Column(JSONB, nullable=True)
    confidence = Column(JSONB, nullable=True)

    # 1 helpful, -1 not helpful, NULL no rating.
    rating = Column(SmallInteger, nullable=True)
    feedback = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    conversation = relationship("Conversation", back_populates="messages")
