"""tenant policies in the database and revocable sessions

Revision ID: c3a1f0d27b64
Revises: b07a0834c338

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app import rls


revision: str = 'c3a1f0d27b64'
down_revision: Union[str, None] = 'b07a0834c338'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('session_version', sa.Integer(), server_default='0', nullable=False))
    rls.apply(op.get_bind())


def downgrade() -> None:
    rls.remove(op.get_bind())
    op.drop_column('app_user', 'session_version')
