"""Foundation: tenants, users, documents, jobs, extraction, checks and history."""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('app_user',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('display_name', sa.String(length=120), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_app_user')),
    sa.UniqueConstraint('email', name=op.f('uq_app_user_email'))
    )
    op.create_table('tenant',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('slug', sa.String(length=60), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('is_demo', sa.Boolean(), nullable=False),
    sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tenant')),
    sa.UniqueConstraint('slug', name=op.f('uq_tenant_slug'))
    )
    op.create_table('audit_event',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('actor_id', sa.UUID(), nullable=True),
    sa.Column('document_id', sa.UUID(), nullable=True),
    sa.Column('action', sa.String(length=60), nullable=False),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['app_user.id'], name=op.f('fk_audit_event_actor_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenant.id'], name=op.f('fk_audit_event_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_event'))
    )
    op.create_index('ix_audit_event_tenant_id_document_id_id', 'audit_event', ['tenant_id', 'document_id', 'id'], unique=False)
    op.create_table('document',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('storage_key', sa.String(length=200), nullable=False),
    sa.Column('original_filename', sa.String(length=200), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('mime', sa.String(length=60), nullable=False),
    sa.Column('byte_size', sa.BigInteger(), nullable=False),
    sa.Column('page_count', sa.Integer(), nullable=False),
    sa.Column('ingestion_source', sa.String(length=30), nullable=False),
    sa.Column('uploaded_by', sa.UUID(), nullable=False),
    sa.Column('state', sa.String(length=30), nullable=False),
    sa.Column('document_type', sa.String(length=40), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('current_run_id', sa.UUID(), nullable=True),
    sa.Column('validation_pass', sa.Integer(), nullable=False),
    sa.Column('duplicate_of_id', sa.UUID(), nullable=True),
    sa.Column('invoice_key', sa.String(length=400), nullable=True),
    sa.Column('failure_code', sa.String(length=60), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("state IN ('queued', 'processing', 'needs_review', 'ready_for_review', 'failed')", name=op.f('ck_document_state')),
    sa.ForeignKeyConstraint(['tenant_id', 'duplicate_of_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_document_tenant_id_duplicate_of_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenant.id'], name=op.f('fk_document_tenant_id')),
    sa.ForeignKeyConstraint(['uploaded_by'], ['app_user.id'], name=op.f('fk_document_uploaded_by')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_document')),
    sa.UniqueConstraint('storage_key', name=op.f('uq_document_storage_key')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_document_tenant_id_id'))
    )
    op.create_index('ix_document_tenant_id_created_at', 'document', ['tenant_id', 'created_at'], unique=False)
    op.create_index('ix_document_tenant_id_invoice_key', 'document', ['tenant_id', 'invoice_key'], unique=False)
    op.create_index('ix_document_tenant_id_sha256', 'document', ['tenant_id', 'sha256'], unique=False)
    op.create_table('membership',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.CheckConstraint("role IN ('tenant_admin', 'uploader', 'reviewer', 'approver', 'auditor')", name=op.f('ck_membership_role')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenant.id'], name=op.f('fk_membership_tenant_id')),
    sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], name=op.f('fk_membership_user_id')),
    sa.PrimaryKeyConstraint('tenant_id', 'user_id', name=op.f('pk_membership'))
    )
    op.create_table('processing_job',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('lease_token', sa.UUID(), nullable=True),
    sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('run_after', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('error_code', sa.String(length=60), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("state IN ('queued', 'running', 'succeeded', 'failed')", name=op.f('ck_processing_job_state')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_processing_job_tenant_id_document_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_processing_job'))
    )
    op.create_index('ix_processing_job_state_run_after', 'processing_job', ['state', 'run_after'], unique=False)
    op.create_table('user_session',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'user_id'], ['membership.tenant_id', 'membership.user_id'], name=op.f('fk_user_session_tenant_id_user_id')),
    sa.PrimaryKeyConstraint('token_hash', name=op.f('pk_user_session'))
    )
    op.create_table('validation_issue',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('pass_no', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=60), nullable=False),
    sa.Column('severity', sa.String(length=10), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('field_keys', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('row_index', sa.Integer(), nullable=True),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("severity IN ('blocking', 'warning')", name=op.f('ck_validation_issue_severity')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_validation_issue_tenant_id_document_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_validation_issue'))
    )
    op.create_index('ix_validation_issue_document_id_pass_no', 'validation_issue', ['document_id', 'pass_no'], unique=False)
    op.create_table('extraction_run',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('job_id', sa.UUID(), nullable=False),
    sa.Column('schema_key', sa.String(length=40), nullable=True),
    sa.Column('schema_version', sa.Integer(), nullable=True),
    sa.Column('engines', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['processing_job.id'], name=op.f('fk_extraction_run_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_extraction_run_tenant_id_document_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_extraction_run')),
    sa.UniqueConstraint('job_id', name=op.f('uq_extraction_run_job_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_extraction_run_tenant_id_id'))
    )
    op.create_table('extracted_field',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('key', sa.String(length=60), nullable=False),
    sa.Column('row_index', sa.Integer(), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('raw_value', sa.Text(), nullable=True),
    sa.Column('normalized_value', sa.Text(), nullable=True),
    sa.Column('current_value', sa.Text(), nullable=True),
    sa.Column('page_index', sa.Integer(), nullable=True),
    sa.Column('box', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('evidence', sa.String(length=10), nullable=False),
    sa.Column('method', sa.String(length=80), nullable=True),
    sa.Column('engine_score', sa.Float(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.CheckConstraint("evidence IN ('box', 'page', 'none')", name=op.f('ck_extracted_field_evidence')),
    sa.CheckConstraint("status IN ('extracted', 'unresolved', 'corrected', 'confirmed')", name=op.f('ck_extracted_field_status')),
    sa.ForeignKeyConstraint(['tenant_id', 'run_id'], ['extraction_run.tenant_id', 'extraction_run.id'], name=op.f('fk_extracted_field_tenant_id_run_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_extracted_field')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_extracted_field_tenant_id_id'))
    )
    op.create_index('uq_extracted_field_slot', 'extracted_field', ['run_id', 'key', 'row_index'], unique=True, postgresql_nulls_not_distinct=True)
    op.create_table('page',
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('page_index', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('width', sa.Integer(), nullable=False),
    sa.Column('height', sa.Integer(), nullable=False),
    sa.Column('rotation', sa.Integer(), nullable=False),
    sa.Column('skew_degrees', sa.Float(), nullable=False),
    sa.Column('text_source', sa.String(length=10), nullable=False),
    sa.Column('mean_engine_score', sa.Float(), nullable=True),
    sa.Column('image_key', sa.String(length=200), nullable=False),
    sa.CheckConstraint("text_source IN ('native', 'ocr')", name=op.f('ck_page_text_source')),
    sa.ForeignKeyConstraint(['tenant_id', 'run_id'], ['extraction_run.tenant_id', 'extraction_run.id'], name=op.f('fk_page_tenant_id_run_id')),
    sa.PrimaryKeyConstraint('run_id', 'page_index', name=op.f('pk_page'))
    )
    op.create_table('field_correction',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('field_id', sa.UUID(), nullable=False),
    sa.Column('old_value', sa.Text(), nullable=True),
    sa.Column('new_value', sa.Text(), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('actor_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['app_user.id'], name=op.f('fk_field_correction_actor_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'document_id'], ['document.tenant_id', 'document.id'], name=op.f('fk_field_correction_tenant_id_document_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'field_id'], ['extracted_field.tenant_id', 'extracted_field.id'], name=op.f('fk_field_correction_tenant_id_field_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_field_correction'))
    )
    op.create_table('text_span',
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('page_index', sa.Integer(), nullable=False),
    sa.Column('span_index', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('box', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('engine_score', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['run_id', 'page_index'], ['page.run_id', 'page.page_index'], name=op.f('fk_text_span_run_id_page_index')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenant.id'], name=op.f('fk_text_span_tenant_id')),
    sa.PrimaryKeyConstraint('run_id', 'page_index', 'span_index', name=op.f('pk_text_span'))
    )

    # Least privilege for the running application. It cannot rewrite history, original
    # readings or a document's identity, even if the application code has a bug.
    role = os.environ.get("PRISM_APP_ROLE", "prism_app")
    for statement in (
        "GRANT SELECT ON tenant, app_user, membership TO {role}",
        "GRANT SELECT, INSERT, DELETE ON user_session TO {role}",
        "GRANT SELECT, INSERT ON audit_event, field_correction, validation_issue, extraction_run, page, text_span TO {role}",
        "GRANT SELECT, INSERT ON document, extracted_field TO {role}",
        "GRANT UPDATE (state, document_type, version, current_run_id, validation_pass, invoice_key, failure_code, updated_at)"
        " ON document TO {role}",
        "GRANT UPDATE (current_value, status) ON extracted_field TO {role}",
        "GRANT SELECT, INSERT, UPDATE ON processing_job TO {role}",
        "GRANT USAGE ON SEQUENCE audit_event_id_seq TO {role}",
    ):
        op.execute(statement.format(role=role))


def downgrade() -> None:
    op.drop_table('text_span')
    op.drop_table('field_correction')
    op.drop_table('page')
    op.drop_index('uq_extracted_field_slot', table_name='extracted_field', postgresql_nulls_not_distinct=True)
    op.drop_table('extracted_field')
    op.drop_table('extraction_run')
    op.drop_index('ix_validation_issue_document_id_pass_no', table_name='validation_issue')
    op.drop_table('validation_issue')
    op.drop_table('user_session')
    op.drop_index('ix_processing_job_state_run_after', table_name='processing_job')
    op.drop_table('processing_job')
    op.drop_table('membership')
    op.drop_index('ix_document_tenant_id_sha256', table_name='document')
    op.drop_index('ix_document_tenant_id_invoice_key', table_name='document')
    op.drop_index('ix_document_tenant_id_created_at', table_name='document')
    op.drop_table('document')
    op.drop_index('ix_audit_event_tenant_id_document_id_id', table_name='audit_event')
    op.drop_table('audit_event')
    op.drop_table('tenant')
    op.drop_table('app_user')
