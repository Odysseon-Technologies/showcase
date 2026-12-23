"""Operator assignment, tickets, booking leads and schedule settings."""
from alembic import op

revision = "0004_operations"
down_revision = "0003_knowledge"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE conversations ADD CONSTRAINT conversation_state CHECK (state IN ('open','queued','human'))")
    op.execute("""ALTER TABLE conversations ADD COLUMN assignee_id uuid,
        ADD CONSTRAINT conversation_assignee FOREIGN KEY (tenant_id,assignee_id) REFERENCES memberships""")
    op.execute("CREATE INDEX conversations_order ON conversations (tenant_id,updated_at DESC,id DESC)")
    op.execute("""CREATE TABLE tickets (
        tenant_id uuid NOT NULL,id uuid NOT NULL,conversation_id uuid NOT NULL,topic text NOT NULL,
        priority text NOT NULL CHECK (priority IN ('normal','high')),
        state text NOT NULL DEFAULT 'open' CHECK (state IN ('open','resolved')),
        version integer NOT NULL DEFAULT 1, assignee_id uuid,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,id), FOREIGN KEY (tenant_id,conversation_id) REFERENCES conversations,
        FOREIGN KEY (tenant_id,assignee_id) REFERENCES memberships
    )""")
    op.execute("CREATE UNIQUE INDEX one_open_ticket ON tickets (tenant_id,conversation_id) WHERE state='open'")
    op.execute("""CREATE TABLE leads (
        tenant_id uuid NOT NULL,id uuid NOT NULL,customer_id uuid NOT NULL,conversation_id uuid NOT NULL,
        booking_id uuid NOT NULL,stage text NOT NULL DEFAULT 'booked' CHECK (stage IN ('booked','cancelled')),
        source text NOT NULL DEFAULT 'web',consent_purpose text NOT NULL DEFAULT 'appointment',
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,id), UNIQUE (tenant_id,booking_id),
        FOREIGN KEY (tenant_id,customer_id,consent_purpose) REFERENCES contact_consents,
        FOREIGN KEY (tenant_id,conversation_id) REFERENCES conversations,
        FOREIGN KEY (tenant_id,booking_id) REFERENCES bookings
    )""")
    op.execute("""INSERT INTO leads (tenant_id,id,customer_id,conversation_id,booking_id,stage,created_at,updated_at)
        SELECT b.tenant_id,b.id,b.customer_id,c.id,b.id,
               CASE WHEN b.status='confirmed' THEN 'booked' ELSE 'cancelled' END,b.created_at,b.updated_at
        FROM bookings b JOIN conversations c ON (b.tenant_id,b.session_id)=(c.tenant_id,c.session_id)""")
    op.execute("ALTER TABLE services ADD COLUMN version integer NOT NULL DEFAULT 1")
    op.execute("ALTER TABLE schedule_rules ADD COLUMN version integer NOT NULL DEFAULT 1")


def downgrade():
    op.drop_column("schedule_rules", "version")
    op.drop_column("services", "version")
    op.drop_table("leads")
    op.drop_table("tickets")
    op.execute("DROP INDEX conversations_order")
    op.drop_constraint("conversation_assignee", "conversations", type_="foreignkey")
    op.drop_column("conversations", "assignee_id")
    op.drop_constraint("conversation_state", "conversations", type_="check")
