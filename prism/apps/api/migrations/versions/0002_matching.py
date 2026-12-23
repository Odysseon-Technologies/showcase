"""Matching: orders, receipts, the comparison made for each invoice, and choices made by people."""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('goods_receipt',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('vendor_name', sa.String(length=300), nullable=False),
    sa.Column('vendor_key', sa.String(length=300), nullable=False),
    sa.Column('reference', sa.String(length=60), nullable=False),
    sa.Column('reference_key', sa.String(length=60), nullable=False),
    sa.Column('order_reference', sa.String(length=60), nullable=False),
    sa.Column('order_key', sa.String(length=60), nullable=False),
    sa.Column('received_on', sa.Date(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=True),
    sa.Column('source_name', sa.String(length=200), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_goods_receipt_tenant_id_document_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenant.id'], name=op.f('fk_goods_receipt_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_goods_receipt')),
    sa.UniqueConstraint('document_id', name=op.f('uq_goods_receipt_document_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_goods_receipt_tenant_id_id'))
    )
    op.create_index('ix_goods_receipt_tenant_id_order_key', 'goods_receipt', ['tenant_id', 'order_key'], unique=False)
    op.create_index('uq_goods_receipt_active', 'goods_receipt', ['tenant_id', 'vendor_key', 'reference_key'], unique=True, postgresql_where=sa.text('active'))
    op.create_table('purchase_order',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('vendor_name', sa.String(length=300), nullable=False),
    sa.Column('vendor_key', sa.String(length=300), nullable=False),
    sa.Column('reference', sa.String(length=60), nullable=False),
    sa.Column('reference_key', sa.String(length=60), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=True),
    sa.Column('source_name', sa.String(length=200), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_purchase_order_tenant_id_document_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenant.id'], name=op.f('fk_purchase_order_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_purchase_order')),
    sa.UniqueConstraint('document_id', name=op.f('uq_purchase_order_document_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_purchase_order_tenant_id_id'))
    )
    op.create_index('ix_purchase_order_tenant_id_reference_key', 'purchase_order', ['tenant_id', 'reference_key'], unique=False)
    op.create_index('uq_purchase_order_active', 'purchase_order', ['tenant_id', 'vendor_key', 'reference_key'], unique=True, postgresql_where=sa.text('active'))
    op.create_table('goods_receipt_line',
    sa.Column('receipt_id', sa.UUID(), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('sku', sa.String(length=300), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('unit', sa.String(length=300), nullable=True),
    sa.Column('accepted', sa.Numeric(), nullable=False),
    sa.Column('rejected', sa.Numeric(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'receipt_id'], ['goods_receipt.tenant_id', 'goods_receipt.id'], name=op.f('fk_goods_receipt_line_tenant_id_receipt_id')),
    sa.PrimaryKeyConstraint('receipt_id', 'line_no', name=op.f('pk_goods_receipt_line'))
    )
    op.create_table('match_run',
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('pass_no', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_match_run_tenant_id_document_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['purchase_order.tenant_id', 'purchase_order.id'], name=op.f('fk_match_run_tenant_id_order_id')),
    sa.PrimaryKeyConstraint('document_id', 'pass_no', name=op.f('pk_match_run'))
    )
    op.create_index('ix_match_run_order_id', 'match_run', ['order_id'], unique=False)
    op.create_table('purchase_order_line',
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('sku', sa.String(length=300), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('unit', sa.String(length=300), nullable=True),
    sa.Column('quantity', sa.Numeric(), nullable=False),
    sa.Column('unit_price', sa.Numeric(), nullable=False),
    sa.Column('billed_before', sa.Numeric(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['purchase_order.tenant_id', 'purchase_order.id'], name=op.f('fk_purchase_order_line_tenant_id_order_id')),
    sa.PrimaryKeyConstraint('order_id', 'line_no', name=op.f('pk_purchase_order_line'))
    )
    op.create_table('line_choice',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('row_index', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('order_line', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('actor_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['app_user.id'], name=op.f('fk_line_choice_actor_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_line_choice_tenant_id_document_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['purchase_order.tenant_id', 'purchase_order.id'], name=op.f('fk_line_choice_tenant_id_order_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'run_id'], ['extraction_run.tenant_id', 'extraction_run.id'], name=op.f('fk_line_choice_tenant_id_run_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_line_choice'))
    )
    op.create_index('ix_line_choice_document_id', 'line_choice', ['document_id'], unique=False)
    op.add_column('document', sa.Column('order_key', sa.String(length=100), nullable=True))
    op.create_index('ix_document_tenant_id_order_key', 'document', ['tenant_id', 'order_key'], unique=False)

    # Comparisons and choices are records: the application can add them but not change them.
    role = os.environ.get("PRISM_APP_ROLE", "prism_app")
    for statement in (
        "GRANT SELECT, INSERT ON match_run, line_choice, purchase_order, goods_receipt TO {role}",
        "GRANT SELECT, INSERT, DELETE ON purchase_order_line, goods_receipt_line TO {role}",
        "GRANT UPDATE (vendor_name, vendor_key, reference, reference_key, currency, source_name, active) ON purchase_order TO {role}",
        "GRANT UPDATE (vendor_name, vendor_key, reference, reference_key, order_reference, order_key, received_on, source_name, active)"
        " ON goods_receipt TO {role}",
        "GRANT UPDATE (order_key) ON document TO {role}",
    ):
        op.execute(statement.format(role=role))


def downgrade() -> None:
    op.drop_index('ix_document_tenant_id_order_key', table_name='document')
    op.drop_column('document', 'order_key')
    op.drop_index('ix_line_choice_document_id', table_name='line_choice')
    op.drop_table('line_choice')
    op.drop_table('purchase_order_line')
    op.drop_index('ix_match_run_order_id', table_name='match_run')
    op.drop_table('match_run')
    op.drop_table('goods_receipt_line')
    op.drop_index('uq_purchase_order_active', table_name='purchase_order', postgresql_where=sa.text('active'))
    op.drop_index('ix_purchase_order_tenant_id_reference_key', table_name='purchase_order')
    op.drop_table('purchase_order')
    op.drop_index('uq_goods_receipt_active', table_name='goods_receipt', postgresql_where=sa.text('active'))
    op.drop_index('ix_goods_receipt_tenant_id_order_key', table_name='goods_receipt')
    op.drop_table('goods_receipt')
