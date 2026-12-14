"""Keep the text read from scanned pages (OCR), and indexing progress

Revision ID: b5e7c2f0a913
Revises: a7c3e5f19d20
Create Date: 2026-12-15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b5e7c2f0a913'
down_revision: Union[str, Sequence[str], None] = 'a7c3e5f19d20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'page_texts',
        sa.Column('document_id', sa.String(), sa.ForeignKey('documents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('page_index', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('engine', sa.String(length=20), nullable=False),
        sa.Column('model', sa.String(length=80), nullable=True),
        sa.Column('agreement', sa.Float(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('document_id', 'page_index'),
    )
    # Columns added as nullable, so the version of the app already running
    # keeps working against this database.
    op.add_column('documents', sa.Column('heartbeat_at', sa.DateTime(), nullable=True))
    op.add_column('documents', sa.Column('scanned_pages', sa.Integer(), nullable=True))
    op.add_column('documents', sa.Column('pages_read', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('documents', 'pages_read')
    op.drop_column('documents', 'scanned_pages')
    op.drop_column('documents', 'heartbeat_at')
    op.drop_table('page_texts')
