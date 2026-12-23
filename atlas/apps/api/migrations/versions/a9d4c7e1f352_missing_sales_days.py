"""days without a row in an imported sales file

Revision ID: a9d4c7e1f352
Revises: f1c8a2b6d940

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a9d4c7e1f352'
down_revision: Union[str, None] = 'f1c8a2b6d940'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('import_batch', sa.Column('missing_days', sa.Integer(), server_default='0', nullable=False))
    op.alter_column('import_batch', 'missing_days', server_default=None)  # only the existing rows needed it


def downgrade() -> None:
    op.drop_column('import_batch', 'missing_days')
