"""Store verified waitlist requests and claimable slot offers."""
from alembic import op

revision = "0008_waitlist"
down_revision = "0007_email_recovery"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE waitlist_entries (
            tenant_id uuid NOT NULL, id uuid NOT NULL, service_id uuid NOT NULL,
            email text NOT NULL, date_from date NOT NULL, date_until date NOT NULL,
            period text NOT NULL CHECK (period IN ('any','morning','afternoon')),
            created_at timestamptz NOT NULL DEFAULT now(), closed_at timestamptz,
            PRIMARY KEY (tenant_id,id),
            FOREIGN KEY (tenant_id,service_id) REFERENCES services (tenant_id,id),
            CHECK (date_until BETWEEN date_from AND date_from + 13)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX waitlist_active_email_service ON waitlist_entries (tenant_id,email,service_id)
        WHERE closed_at IS NULL
    """)
    op.execute("""
        CREATE INDEX waitlist_queue_order ON waitlist_entries (tenant_id,service_id,created_at,id)
        WHERE closed_at IS NULL
    """)
    op.execute("""
        CREATE TABLE waitlist_offers (
            tenant_id uuid NOT NULL, id uuid NOT NULL, entry_id uuid NOT NULL,
            opening_id uuid NOT NULL, hold_id uuid NOT NULL,
            token_hash char(64) NOT NULL UNIQUE, delivery_code text,
            status text NOT NULL DEFAULT 'offered'
                CHECK (status IN ('offered','claimed','passed','expired','delivery_failed')),
            attempts integer NOT NULL DEFAULT 0, next_attempt_at timestamptz NOT NULL DEFAULT now(),
            sent_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id,id),
            UNIQUE (tenant_id,opening_id,entry_id), UNIQUE (tenant_id,hold_id),
            FOREIGN KEY (tenant_id,entry_id) REFERENCES waitlist_entries,
            FOREIGN KEY (tenant_id,opening_id) REFERENCES bookings,
            FOREIGN KEY (tenant_id,hold_id) REFERENCES availability_holds
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX waitlist_one_live_per_opening ON waitlist_offers (tenant_id,opening_id)
        WHERE status='offered'
    """)
    op.execute("""
        CREATE UNIQUE INDEX waitlist_one_live_per_entry ON waitlist_offers (tenant_id,entry_id)
        WHERE status='offered'
    """)
    op.execute("""
        CREATE INDEX waitlist_delivery_due ON waitlist_offers (next_attempt_at)
        WHERE status='offered' AND delivery_code IS NOT NULL
    """)


def downgrade():
    op.execute("""
        UPDATE availability_holds h SET expires_at=LEAST(h.expires_at,clock_timestamp())
        FROM waitlist_offers o WHERE (h.tenant_id,h.id)=(o.tenant_id,o.hold_id)
    """)
    op.drop_table("waitlist_offers")
    op.drop_table("waitlist_entries")
