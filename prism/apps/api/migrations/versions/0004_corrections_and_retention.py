"""A type chosen by a person, line items removed by a person, and files deleted after a while."""

import os

import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

BEFORE = "'extracted', 'unresolved', 'corrected', 'confirmed'"


def upgrade() -> None:
    op.add_column('document', sa.Column('chosen_type', sa.String(length=40), nullable=True))
    op.add_column('document', sa.Column('content_deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint(op.f('ck_extracted_field_status'), 'extracted_field')
    op.create_check_constraint(op.f('ck_extracted_field_status'), 'extracted_field', f"status IN ({BEFORE}, 'removed')")
    op.execute(f"GRANT UPDATE (chosen_type) ON document TO {os.environ.get('PRISM_APP_ROLE', 'prism_app')}")


def downgrade() -> None:
    # The older version cannot hide a line, so removed ones come back and a person looks again.
    op.execute("UPDATE document SET state = 'needs_review' WHERE state = 'ready_for_review' AND current_run_id IN "
               "(SELECT run_id FROM extracted_field WHERE status = 'removed')")
    op.execute("UPDATE extracted_field SET status = 'extracted' WHERE status = 'removed'")
    op.drop_constraint(op.f('ck_extracted_field_status'), 'extracted_field')
    op.create_check_constraint(op.f('ck_extracted_field_status'), 'extracted_field', f"status IN ({BEFORE})")
    op.drop_column('document', 'content_deleted_at')
    op.drop_column('document', 'chosen_type')
