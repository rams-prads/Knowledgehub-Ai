"""Add chunk section/page metadata, full-text search column, and document error message

Revision ID: b3d1a7c42f10
Revises: 055cd37bbe9d
Create Date: 2026-08-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'b3d1a7c42f10'
down_revision: Union[str, Sequence[str], None] = '055cd37bbe9d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "chunks",
        sa.Column("section_title", sa.String(300), nullable=True),
    )
    op.add_column(
        "chunks",
        sa.Column("page_start", sa.Integer(), nullable=True),
    )
    op.add_column(
        "chunks",
        sa.Column("page_end", sa.Integer(), nullable=True),
    )
    op.add_column(
        "chunks",
        sa.Column(
            "text_search",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', text)", persisted=True),
            nullable=True,
        ),
    )
    op.create_index(
        "idx_chunk_text_search_gin",
        "chunks",
        ["text_search"],
        unique=False,
        postgresql_using="gin",
    )
    op.add_column(
        "documents",
        sa.Column("error_message", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("documents", "error_message")
    op.drop_index("idx_chunk_text_search_gin", table_name="chunks")
    op.drop_column("chunks", "text_search")
    op.drop_column("chunks", "page_end")
    op.drop_column("chunks", "page_start")
    op.drop_column("chunks", "section_title")
