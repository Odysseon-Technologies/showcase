"""Support session-scoped booking changes and retain appointment history."""
from alembic import op

revision = "0006_appointment_management"
down_revision = "0005_evidence"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE bookings ADD CONSTRAINT bookings_session_identity UNIQUE (tenant_id,session_id,id)
    """)
    op.execute("""
        ALTER TABLE availability_holds
        ADD COLUMN replacement_booking_id uuid,
        ADD COLUMN replacement_version integer,
        ADD COLUMN applied_at timestamptz,
        ADD CONSTRAINT replacement_booking_scope FOREIGN KEY (tenant_id,session_id,replacement_booking_id)
            REFERENCES bookings (tenant_id,session_id,id),
        ADD CONSTRAINT replacement_booking_state CHECK (
            (replacement_booking_id IS NULL AND replacement_version IS NULL AND applied_at IS NULL)
            OR (replacement_booking_id IS NOT NULL AND replacement_version IS NOT NULL AND replacement_version > 0)
        )
    """)
    op.execute("""
        CREATE INDEX availability_holds_replacement ON availability_holds (tenant_id,replacement_booking_id)
        WHERE replacement_booking_id IS NOT NULL AND applied_at IS NULL
    """)
    op.execute("""
        ALTER TABLE booking_events
        ADD COLUMN actor_kind text,
        ADD COLUMN slot_start timestamptz,
        ADD COLUMN slot_end timestamptz,
        ADD COLUMN previous_slot_start timestamptz,
        ADD COLUMN previous_slot_end timestamptz
    """)
    op.execute("""
        UPDATE booking_events event
        SET actor_kind=CASE WHEN event.kind='confirmed' THEN 'public_session'
                            WHEN event.kind='cancelled' THEN 'staff' END,
            slot_start=booking.starts_at, slot_end=booking.ends_at
        FROM bookings booking
        WHERE (event.tenant_id,event.booking_id)=(booking.tenant_id,booking.id)
    """)
    op.execute("CREATE INDEX booking_events_history ON booking_events (tenant_id,booking_id,id DESC)")


def downgrade():
    op.execute("DROP INDEX booking_events_history")
    for column in ("previous_slot_end", "previous_slot_start", "slot_end", "slot_start", "actor_kind"):
        op.drop_column("booking_events", column)
    # Replacement holds from this version must never become ordinary bookable holds.
    op.execute("""
        UPDATE availability_holds SET expires_at=LEAST(expires_at,clock_timestamp())
        WHERE replacement_booking_id IS NOT NULL
    """)
    op.execute("DROP INDEX availability_holds_replacement")
    op.drop_constraint("replacement_booking_scope", "availability_holds", type_="foreignkey")
    op.drop_constraint("replacement_booking_state", "availability_holds", type_="check")
    for column in ("applied_at", "replacement_version", "replacement_booking_id"):
        op.drop_column("availability_holds", column)
    op.drop_constraint("bookings_session_identity", "bookings", type_="unique")
