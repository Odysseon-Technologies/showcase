"""Add email challenges and verified appointment sessions."""
from alembic import op

revision = "0007_email_recovery"
down_revision = "0006_appointment_management"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE public_sessions ADD COLUMN verified_email text")
    op.execute("""
        CREATE TABLE booking_recovery_challenges (
            tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE,
            token_hash char(64) NOT NULL,
            email text NOT NULL,
            expires_at timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, token_hash)
        )
    """)
    op.execute("CREATE INDEX booking_recovery_expiry ON booking_recovery_challenges (expires_at)")
    op.execute("CREATE INDEX customers_recovery_email ON customers (tenant_id, email)")
    op.drop_constraint("replacement_booking_scope", "availability_holds", type_="foreignkey")
    op.execute("""
        ALTER TABLE availability_holds
        ADD CONSTRAINT replacement_booking_scope FOREIGN KEY (tenant_id,replacement_booking_id)
            REFERENCES bookings (tenant_id,id)
    """)


def downgrade():
    op.drop_constraint("replacement_booking_scope", "availability_holds", type_="foreignkey")
    op.execute("""
        DELETE FROM availability_holds h USING bookings b
        WHERE (h.tenant_id,h.replacement_booking_id)=(b.tenant_id,b.id)
          AND h.session_id<>b.session_id
    """)
    op.execute("""
        ALTER TABLE availability_holds
        ADD CONSTRAINT replacement_booking_scope FOREIGN KEY (tenant_id,session_id,replacement_booking_id)
            REFERENCES bookings (tenant_id,session_id,id)
    """)
    op.execute("DROP INDEX customers_recovery_email")
    op.drop_table("booking_recovery_challenges")
    op.drop_column("public_sessions", "verified_email")
