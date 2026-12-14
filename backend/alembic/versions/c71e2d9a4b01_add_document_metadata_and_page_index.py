"""Add document metadata (hash, size, type, pages, warnings) and chunk page_index

Revision ID: c71e2d9a4b01
Revises: b3d1a7c42f10
Create Date: 2026-12-14

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c71e2d9a4b01'
down_revision: Union[str, Sequence[str], None] = 'b3d1a7c42f10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("content_hash", sa.String(64), nullable=True))
    op.add_column("documents", sa.Column("file_size", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("file_type", sa.String(10), nullable=True))
    op.add_column("documents", sa.Column("page_count", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("warnings", sa.Text(), nullable=True))
    op.create_index("idx_documents_content_hash", "documents", ["content_hash"])

    # Physical page (1-based) where the chunk starts, for opening the file
    # at the right place; page_start keeps the printed page number.
    op.add_column("chunks", sa.Column("page_index", sa.Integer(), nullable=True))
    op.create_index("idx_chunks_document_index", "chunks", ["document_id", "chunk_index"])

    # Existing PDFs without /PageLabels (like the GGSIPU compilation) store
    # the physical position in page_start already.
    op.execute("UPDATE chunks SET page_index = page_start WHERE page_index IS NULL")
    op.execute(
        "UPDATE documents SET file_type = lower(substring(original_filename from '\\.([A-Za-z0-9]+)$')) "
        "WHERE file_type IS NULL"
    )


def downgrade() -> None:
    op.drop_index("idx_chunks_document_index", table_name="chunks")
    op.drop_column("chunks", "page_index")
    op.drop_index("idx_documents_content_hash", table_name="documents")
    op.drop_column("documents", "warnings")
    op.drop_column("documents", "page_count")
    op.drop_column("documents", "file_type")
    op.drop_column("documents", "file_size")
    op.drop_column("documents", "content_hash")
