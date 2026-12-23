"""Queue appointment reminders by schedule revision and record customer attendance."""
from alembic import op

revision = "0009_appointment_reminders"
down_revision = "0008_waitlist"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE bookings ADD COLUMN attendance_confirmed_at timestamptz")
    op.execute("""
        CREATE TABLE appointment_reminders (
            tenant_id uuid NOT NULL, booking_id uuid NOT NULL, booking_version integer NOT NULL,
            expires_at timestamptz NOT NULL, token_hash char(64) NOT NULL UNIQUE, delivery_code text,
            attempts integer NOT NULL DEFAULT 0, next_attempt_at timestamptz NOT NULL DEFAULT now(),
            sent_at timestamptz,
            PRIMARY KEY (tenant_id,booking_id,booking_version),
            FOREIGN KEY (tenant_id,booking_id) REFERENCES bookings (tenant_id,id)
        )
    """)
    op.execute("""
        CREATE INDEX appointment_reminders_due ON appointment_reminders (next_attempt_at)
        WHERE delivery_code IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX bookings_reminder_window ON bookings (starts_at,tenant_id,id)
        WHERE status='confirmed'
    """)


def downgrade():
    op.execute("DROP INDEX bookings_reminder_window")
    op.drop_table("appointment_reminders")
    op.drop_column("bookings", "attendance_confirmed_at")
