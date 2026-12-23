"""import warnings, repeated imports, pooled forecast errors and ordered ranges

Revision ID: f1c8a2b6d940
Revises: d7e42b9c1a55

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f1c8a2b6d940'
down_revision: Union[str, None] = 'd7e42b9c1a55'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RANGE = 'ck_forecast_point_ck_forecast_point_range'
ONCE = 'uq_import_batch_tenant_kind_checksum'


def upgrade() -> None:
    op.add_column('import_batch', sa.Column('warnings', sa.JSON(), server_default='[]', nullable=False))
    op.alter_column('import_batch', 'warnings', server_default=None)  # only the existing rows needed it
    op.drop_constraint(ONCE, 'import_batch', type_='unique')
    op.create_index('uq_import_batch_waiting', 'import_batch', ['tenant_id', 'kind', 'checksum'], unique=True,
                    postgresql_where=sa.text("status <> 'committed'"))
    op.add_column('backtest_fold', sa.Column('days', sa.Integer(), nullable=True))
    op.add_column('backtest_fold', sa.Column('actual', sa.Numeric(precision=18, scale=4), nullable=True))
    op.create_check_constraint(op.f(RANGE), 'forecast_point', '(p10 IS NULL AND p90 IS NULL) OR (p10 <= p50 AND p50 <= p90)')


def downgrade() -> None:
    op.drop_constraint(op.f(RANGE), 'forecast_point', type_='check')
    op.drop_column('backtest_fold', 'actual')
    op.drop_column('backtest_fold', 'days')
    op.drop_index('uq_import_batch_waiting', 'import_batch')
    # Fails when a file was imported twice since the upgrade. Then restore the backup from before the upgrade instead.
    op.create_unique_constraint(ONCE, 'import_batch', ['tenant_id', 'kind', 'checksum'])
    op.drop_column('import_batch', 'warnings')
