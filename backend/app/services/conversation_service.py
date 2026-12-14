"""Saved conversations: chat history, feedback and export."""

import io
import re
import uuid
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.conversation import Conversation, Message
from app.providers.gemini_provider import ChatTurn

TITLE_CHARS = 80


def make_title(question: str) -> str:

    title = " ".join(question.split())

    if len(title) > TITLE_CHARS:
        title = title[:TITLE_CHARS].rsplit(" ", 1)[0] + "…"

    return title or "New conversation"


class ConversationService:

    # ------------------------------------------------------------ reading

    def _query(self, db: Session, user_id: str | None):

        query = db.query(Conversation)

        # In single-user mode every conversation has user_id NULL.
        return query.filter(Conversation.user_id.is_(None) if user_id is None else Conversation.user_id == user_id)

    def get(self, db: Session, conversation_id: str, user_id: str | None = None) -> Conversation | None:

        return self._query(db, user_id).filter(Conversation.id == conversation_id).first()

    def list_conversations(self, db: Session, user_id: str | None = None, search: str | None = None, limit: int = 100):

        query = self._query(db, user_id)

        if search:
            pattern = f"%{search.strip()}%"
            matching = db.query(Message.conversation_id).filter(Message.content.ilike(pattern))
            query = query.filter(Conversation.title.ilike(pattern) | Conversation.id.in_(matching))

        conversations = query.order_by(Conversation.updated_at.desc()).limit(limit).all()

        counts = dict(
            db.query(Message.conversation_id, func.count(Message.id))
            .filter(Message.conversation_id.in_([c.id for c in conversations]))
            .group_by(Message.conversation_id)
            .all()
        ) if conversations else {}

        for conversation in conversations:
            conversation.message_count = counts.get(conversation.id, 0)

        return conversations

    def history(self, db: Session, conversation_id: str, user_id: str | None = None) -> list[ChatTurn]:

        conversation = self.get(db, conversation_id, user_id)

        if conversation is None:
            return []

        return [ChatTurn(m.role, m.content) for m in conversation.messages]

    # ------------------------------------------------------------ writing

    def save_exchange(
        self,
        db: Session,
        question: str,
        answer: str,
        payload: dict,
        mode: str = "answer",
        conversation_id: str | None = None,
        user_id: str | None = None,
    ) -> dict:
        """Store one question and its answer. Creates the conversation when
        conversation_id is empty or unknown."""

        conversation = self.get(db, conversation_id, user_id) if conversation_id else None
        now = datetime.utcnow()

        if conversation is None:
            conversation = Conversation(
                id=conversation_id if conversation_id and re.fullmatch(r"[\w-]{8,64}", conversation_id) else f"conv_{uuid.uuid4().hex}",
                title=make_title(question),
                mode=mode,
                user_id=user_id,
                created_at=now,
                updated_at=now,
            )
            db.add(conversation)
            position = 0

        else:
            position = (
                db.query(func.coalesce(func.max(Message.position), -1))
                .filter(Message.conversation_id == conversation.id)
                .scalar()
                + 1
            )

        user_message = Message(
            id=f"msg_{uuid.uuid4().hex}",
            conversation_id=conversation.id,
            position=position,
            role="user",
            content=question,
            mode=mode,
            created_at=now,
        )

        assistant_message = Message(
            id=f"msg_{uuid.uuid4().hex}",
            conversation_id=conversation.id,
            position=position + 1,
            role="assistant",
            content=answer,
            mode=mode,
            sources=payload.get("sources"),
            verification=payload.get("verification"),
            query=payload.get("query"),
            confidence=payload.get("confidence"),
            created_at=datetime.utcnow(),
        )

        db.add_all([user_message, assistant_message])
        conversation.updated_at = datetime.utcnow()
        conversation.mode = mode
        db.commit()

        return {
            "conversation_id": conversation.id,
            "conversation_title": conversation.title,
            "user_message_id": user_message.id,
            "message_id": assistant_message.id,
        }

    def rename(self, db: Session, conversation: Conversation, title: str) -> Conversation:

        conversation.title = title.strip()
        db.commit()
        db.refresh(conversation)
        return conversation

    def delete(self, db: Session, conversation: Conversation) -> None:

        db.delete(conversation)
        db.commit()

    def set_feedback(
        self,
        db: Session,
        message_id: str,
        rating: int,
        comment: str | None,
        user_id: str | None = None,
    ) -> Message | None:

        message = (
            db.query(Message)
            .join(Conversation)
            .filter(Message.id == message_id, Message.role == "assistant")
            .filter(Conversation.user_id.is_(None) if user_id is None else Conversation.user_id == user_id)
            .first()
        )

        if message is None:
            return None

        message.rating = rating or None
        message.feedback = (comment or "").strip() or None
        db.commit()
        db.refresh(message)
        return message

    def feedback_summary(self, db: Session, limit: int = 20) -> dict:

        helpful = db.query(func.count(Message.id)).filter(Message.rating == 1).scalar()
        not_helpful = db.query(func.count(Message.id)).filter(Message.rating == -1).scalar()

        recent = (
            db.query(Message)
            .filter(Message.rating == -1)
            .order_by(Message.created_at.desc())
            .limit(limit)
            .all()
        )

        rows = []

        for message in recent:

            question = (
                db.query(Message.content)
                .filter(
                    Message.conversation_id == message.conversation_id,
                    Message.position == message.position - 1,
                )
                .scalar()
            )

            rows.append(
                {
                    "message_id": message.id,
                    "conversation_id": message.conversation_id,
                    "question": question,
                    "answer": message.content,
                    "feedback": message.feedback,
                    "created_at": message.created_at.isoformat(),
                }
            )

        return {"helpful": helpful, "not_helpful": not_helpful, "recent_not_helpful": rows}

    # ------------------------------------------------------------- export

    @staticmethod
    def _source_lines(message: Message) -> list[str]:

        lines = []
        seen = set()

        for source in message.sources or []:

            if source.get("is_neighbor"):
                continue

            key = (source.get("filename"), source.get("section_title"), source.get("page_start"))

            if key in seen:
                continue

            seen.add(key)
            label = source.get("section_title") or "Untitled passage"
            where = source.get("filename") or ""

            if source.get("page_start") is not None:
                where += f", p. {source['page_start']}"

            lines.append(f"{label} ({where})")

        return lines

    def export_markdown(self, conversation: Conversation) -> str:

        out = [
            f"# {conversation.title}",
            "",
            f"Exported from KnowledgeHub AI on {datetime.utcnow():%d %B %Y}.",
            "",
        ]

        for message in conversation.messages:

            if message.role == "user":
                label = "Question" + (" (dispute analysis)" if message.mode == "dispute" else "")
                out += [f"## {label}", "", message.content, ""]
                continue

            out += ["### Answer", "", message.content, ""]
            sources = self._source_lines(message)

            if sources:
                out += ["**Sources**", ""] + [f"- {line}" for line in sources] + [""]

            verification = message.verification or {}

            if verification.get("quotes_total"):
                out += [
                    f"*Quotes checked against the documents: "
                    f"{verification.get('quotes_verified', 0)} of {verification['quotes_total']} found word for word.*",
                    "",
                ]

        return "\n".join(out).rstrip() + "\n"

    def export_docx(self, conversation: Conversation) -> bytes:

        import docx
        from docx.shared import Pt

        document = docx.Document()
        style = document.styles["Normal"]
        style.font.name = "Calibri"
        style.font.size = Pt(11)

        document.add_heading(conversation.title, level=1)
        document.add_paragraph(f"Exported from KnowledgeHub AI on {datetime.utcnow():%d %B %Y}.")

        for message in conversation.messages:

            if message.role == "user":
                label = "Question" + (" (dispute analysis)" if message.mode == "dispute" else "")
                document.add_heading(label, level=2)
                document.add_paragraph(message.content)
                continue

            document.add_heading("Answer", level=3)
            self._markdown_to_docx(document, message.content)

            sources = self._source_lines(message)

            if sources:
                document.add_paragraph().add_run("Sources").bold = True

                for line in sources:
                    document.add_paragraph(line, style="List Bullet")

        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    @staticmethod
    def _markdown_to_docx(document, text: str) -> None:
        """Enough Markdown for answers: headings, quotes, bullets, bold."""

        def add_runs(paragraph, line):

            for part in re.split(r"(\*\*[^*]+\*\*)", line):

                if part.startswith("**") and part.endswith("**") and len(part) > 4:
                    paragraph.add_run(part[2:-2]).bold = True
                elif part:
                    paragraph.add_run(part.replace("*", ""))

        for line in text.splitlines():

            stripped = line.strip()

            if not stripped:
                continue

            heading = re.match(r"^(#{1,6})\s+(.*)", stripped)

            if heading:
                document.add_heading(heading.group(2).replace("*", ""), level=min(len(heading.group(1)) + 2, 9))

            elif stripped.startswith(">"):
                add_runs(document.add_paragraph(style="Intense Quote"), stripped.lstrip("> ").strip())

            elif re.match(r"^[-*]\s+", stripped):
                add_runs(document.add_paragraph(style="List Bullet"), re.sub(r"^[-*]\s+", "", stripped))

            elif re.match(r"^\d+[.)]\s+", stripped):
                add_runs(document.add_paragraph(style="List Number"), re.sub(r"^\d+[.)]\s+", "", stripped))

            else:
                add_runs(document.add_paragraph(), stripped)
