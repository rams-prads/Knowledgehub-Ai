"""Keep a copy of uploaded files in the database (optional)

Revision ID: f3a9d2b6c814
Revises: e9b2c7d15a48
Create Date: 2026-12-14

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f3a9d2b6c814'
down_revision: Union[str, Sequence[str], None] = 'e9b2c7d15a48'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'document_files',
        sa.Column('document_id', sa.String(), nullable=False),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('document_id'),
    )


def downgrade() -> None:
    op.drop_table('document_files')
