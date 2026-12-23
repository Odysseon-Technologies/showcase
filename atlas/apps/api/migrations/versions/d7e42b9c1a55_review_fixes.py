"""draft versions, missing constraints and the workspace policy

Revision ID: d7e42b9c1a55
Revises: c3a1f0d27b64

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app import rls


revision: str = 'd7e42b9c1a55'
down_revision: Union[str, None] = 'c3a1f0d27b64'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHECKS = (
    ('inventory_snapshot', 'ck_inventory_snapshot_ck_inv_snap_unusable_nonneg', 'unusable >= 0'),
    ('po_line', 'ck_po_line_ck_po_line_status', "status IN ('open', 'closed', 'cancelled')"),
    ('recommendation_line', 'ck_recommendation_line_ck_recommendation_line_qty_nonneg', 'order_qty >= 0 AND suggested_qty >= 0'),
)


def upgrade() -> None:
    op.add_column('recommendation_run', sa.Column('version', sa.Integer(), server_default='1', nullable=False))
    op.create_unique_constraint('uq_dataset_version_tenant_checksum', 'dataset_version', ['tenant_id', 'checksum'])
    op.create_index('ix_audit_event_tenant_entity', 'audit_event', ['tenant_id', 'entity', 'entity_id'])
    for table, name, rule in CHECKS:
        op.create_check_constraint(op.f(name), table, rule)
    rls.apply(op.get_bind())


def downgrade() -> None:
    for table, name, _ in CHECKS:
        op.drop_constraint(op.f(name), table, type_='check')
    op.drop_index('ix_audit_event_tenant_entity', 'audit_event')
    op.drop_constraint('uq_dataset_version_tenant_checksum', 'dataset_version', type_='unique')
    op.drop_column('recommendation_run', 'version')
