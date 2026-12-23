"""Approval and export: decisions, goods used up by them, accepted differences and export files."""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

BEFORE = "'queued', 'processing', 'needs_review', 'ready_for_review', 'failed'"


def upgrade() -> None:
    op.create_table('export_batch',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('number', sa.Integer(), nullable=False),
    sa.Column('request_key', sa.UUID(), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['app_user.id'], name=op.f('fk_export_batch_created_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenant.id'], name=op.f('fk_export_batch_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_export_batch')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_export_batch_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_export_batch_tenant_id_number')),
    sa.UniqueConstraint('tenant_id', 'request_key', name=op.f('uq_export_batch_tenant_id_request_key'))
    )
    op.create_table('approval',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('submitted_by', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('decided_by', sa.UUID(), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reason', sa.String(length=500), nullable=True),
    sa.Column('pass_no', sa.Integer(), nullable=True),
    sa.Column('document_version', sa.Integer(), nullable=True),
    sa.Column('vendor_key', sa.String(length=300), nullable=True),
    sa.Column('order_key', sa.String(length=100), nullable=True),
    sa.Column('cancelled_because', sa.Text(), nullable=True),
    sa.Column('outdated_because', sa.Text(), nullable=True),
    sa.CheckConstraint("status IN ('submitted', 'approved', 'rejected', 'cancelled')", name=op.f('ck_approval_status')),
    sa.ForeignKeyConstraint(['decided_by'], ['app_user.id'], name=op.f('fk_approval_decided_by')),
    sa.ForeignKeyConstraint(['submitted_by'], ['app_user.id'], name=op.f('fk_approval_submitted_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_approval_tenant_id_document_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_approval')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_approval_tenant_id_id'))
    )
    op.create_index('ix_approval_tenant_id_order_key', 'approval', ['tenant_id', 'order_key'], unique=False)
    op.create_index('uq_approval_open', 'approval', ['document_id'], unique=True, postgresql_where=sa.text("status IN ('submitted', 'approved')"))
    op.create_table('approval_line',
    sa.Column('approval_id', sa.UUID(), nullable=False),
    sa.Column('order_line', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('sku', sa.String(length=300), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('unit', sa.String(length=300), nullable=True),
    sa.Column('quantity', sa.Numeric(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'approval_id'], ['approval.tenant_id', 'approval.id'], name=op.f('fk_approval_line_tenant_id_approval_id')),
    sa.PrimaryKeyConstraint('approval_id', 'order_line', name=op.f('pk_approval_line'))
    )
    op.create_table('export_line',
    sa.Column('batch_id', sa.UUID(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('approval_id', sa.UUID(), nullable=False),
    sa.Column('record', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'approval_id'], ['approval.tenant_id', 'approval.id'], name=op.f('fk_export_line_tenant_id_approval_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'batch_id'], ['export_batch.tenant_id', 'export_batch.id'], name=op.f('fk_export_line_tenant_id_batch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_export_line_tenant_id_document_id')),
    sa.PrimaryKeyConstraint('batch_id', 'position', name=op.f('pk_export_line')),
    sa.UniqueConstraint('document_id', name=op.f('uq_export_line_document_id'))
    )
    op.create_table('accepted_difference',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('code', sa.String(length=60), nullable=False),
    sa.Column('row_index', sa.Integer(), nullable=True),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('actor_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['app_user.id'], name=op.f('fk_accepted_difference_actor_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_accepted_difference_tenant_id_document_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'run_id'], ['extraction_run.tenant_id', 'extraction_run.id'], name=op.f('fk_accepted_difference_tenant_id_run_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_accepted_difference'))
    )
    op.create_index('ix_accepted_difference_document_id', 'accepted_difference', ['document_id'], unique=False)
    op.drop_constraint(op.f('ck_document_state'), 'document')
    op.create_check_constraint(op.f('ck_document_state'), 'document',
                               f"state IN ({BEFORE}, 'awaiting_approval', 'approved', 'rejected', 'exported')")

    # What was approved, accepted and exported can be added but not rewritten.
    role = os.environ.get("PRISM_APP_ROLE", "prism_app")
    for statement in (
        "GRANT SELECT, INSERT ON approval, approval_line, accepted_difference, export_batch, export_line TO {role}",
        "GRANT UPDATE (status, decided_by, decided_at, reason, pass_no, document_version, vendor_key, order_key, cancelled_because,"
        " outdated_because) ON approval TO {role}",
    ):
        op.execute(statement.format(role=role))


def downgrade() -> None:
    op.drop_index('ix_accepted_difference_document_id', table_name='accepted_difference')
    op.drop_table('accepted_difference')
    op.drop_table('export_line')
    op.drop_table('approval_line')
    op.drop_index('uq_approval_open', table_name='approval', postgresql_where=sa.text("status IN ('submitted', 'approved')"))
    op.drop_index('ix_approval_tenant_id_order_key', table_name='approval')
    op.drop_table('approval')
    op.drop_table('export_batch')
    # Decisions cannot be kept in the older version, so those invoices wait for a person again.
    op.execute("UPDATE document SET state = 'needs_review' WHERE state IN ('awaiting_approval', 'approved', 'rejected', 'exported')")
    op.drop_constraint(op.f('ck_document_state'), 'document')
    op.create_check_constraint(op.f('ck_document_state'), 'document', f"state IN ({BEFORE})")
