"""Hold the pieces of a file sent in parts

Revision ID: a7c3e5f19d20
Revises: f3a9d2b6c814
Create Date: 2026-12-14

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c3e5f19d20'
down_revision: Union[str, Sequence[str], None] = 'f3a9d2b6c814'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'upload_parts',
        sa.Column('upload_id', sa.String(length=64), nullable=False),
        sa.Column('part_index', sa.Integer(), nullable=False),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('upload_id', 'part_index'),
    )


def downgrade() -> None:
    op.drop_table('upload_parts')
