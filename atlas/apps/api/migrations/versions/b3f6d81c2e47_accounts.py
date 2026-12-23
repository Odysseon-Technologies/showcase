"""member access, one-time password links and two-step sign-in

Revision ID: b3f6d81c2e47
Revises: a9d4c7e1f352

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app import rls


revision: str = 'b3f6d81c2e47'
down_revision: Union[str, None] = 'a9d4c7e1f352'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('link_hash', sa.String(64), nullable=True))
    op.add_column('app_user', sa.Column('link_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('app_user', sa.Column('second_factor_secret', sa.String(256), nullable=True))
    op.add_column('app_user', sa.Column('second_factor_on', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('app_user', sa.Column('second_factor_step', sa.BigInteger(), server_default='0', nullable=False))
    op.add_column('app_user', sa.Column('recovery_hashes', sa.JSON(), server_default='[]', nullable=False))
    op.alter_column('app_user', 'recovery_hashes', server_default=None)  # only the existing rows needed it
    op.add_column('membership', sa.Column('active', sa.Boolean(), server_default='true', nullable=False))
    op.add_column('tenant', sa.Column('second_factor_required', sa.Boolean(), server_default='false', nullable=False))
    op.drop_index('ix_membership_user_id', table_name='membership')
    op.create_index('ix_membership_user_id', 'membership', ['user_id'], unique=True)
    rls.apply(op.get_bind())


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS new_user ON app_user")
    op.execute(f"REVOKE INSERT ON app_user, membership FROM {rls.APP_ROLE}")
    op.drop_index('ix_membership_user_id', table_name='membership')
    op.create_index('ix_membership_user_id', 'membership', ['user_id'], unique=False)
    op.drop_column('tenant', 'second_factor_required')
    op.drop_column('membership', 'active')
    for name in ('recovery_hashes', 'second_factor_step', 'second_factor_on', 'second_factor_secret', 'link_expires_at', 'link_hash'):
        op.drop_column('app_user', name)
