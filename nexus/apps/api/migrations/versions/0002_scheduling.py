"""Public sessions, conversations, resource calendar, consents and bookings."""
from alembic import op

revision = "0002_scheduling"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None

SCHEMA = (
    """CREATE TABLE resources (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE, id uuid NOT NULL,
        name text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (tenant_id, id)
    )""",
    """CREATE TABLE service_resources (
        tenant_id uuid NOT NULL, service_id uuid NOT NULL, resource_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, service_id, resource_id),
        FOREIGN KEY (tenant_id, service_id) REFERENCES services ON DELETE CASCADE,
        FOREIGN KEY (tenant_id, resource_id) REFERENCES resources ON DELETE CASCADE
    )""",
    """CREATE TABLE schedule_rules (
        tenant_id uuid NOT NULL, resource_id uuid NOT NULL,
        weekday smallint NOT NULL CHECK (weekday BETWEEN 0 AND 6),
        opens time NOT NULL, closes time NOT NULL CHECK (closes > opens),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, resource_id, weekday),
        FOREIGN KEY (tenant_id, resource_id) REFERENCES resources ON DELETE CASCADE
    )""",
    """CREATE TABLE schedule_exceptions (
        tenant_id uuid NOT NULL, resource_id uuid NOT NULL, local_date date NOT NULL, reason text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, resource_id, local_date),
        FOREIGN KEY (tenant_id, resource_id) REFERENCES resources ON DELETE CASCADE
    )""",
    """CREATE TABLE public_sessions (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE, id uuid NOT NULL,
        token_hash char(64) UNIQUE NOT NULL, expires_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id)
    )""",
    """CREATE TABLE conversations (
        tenant_id uuid NOT NULL, id uuid NOT NULL, session_id uuid NOT NULL, state text NOT NULL DEFAULT 'open',
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, session_id),
        FOREIGN KEY (tenant_id, session_id) REFERENCES public_sessions ON DELETE CASCADE
    )""",
    """CREATE TABLE customers (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE, id uuid NOT NULL,
        session_id uuid NOT NULL, email text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, session_id, email),
        UNIQUE (tenant_id, session_id, id),
        FOREIGN KEY (tenant_id, session_id) REFERENCES public_sessions
    )""",
    """CREATE TABLE contact_consents (
        tenant_id uuid NOT NULL, customer_id uuid NOT NULL, purpose text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, customer_id, purpose),
        FOREIGN KEY (tenant_id, customer_id) REFERENCES customers
    )""",
    """CREATE TABLE availability_holds (
        tenant_id uuid NOT NULL, id uuid NOT NULL, session_id uuid NOT NULL,
        service_id uuid NOT NULL, resource_id uuid NOT NULL, starts_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL CHECK (ends_at > starts_at), expires_at timestamptz NOT NULL,
        token_hash char(64) UNIQUE NOT NULL, contact_email text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, session_id, id),
        FOREIGN KEY (tenant_id, session_id) REFERENCES public_sessions,
        FOREIGN KEY (tenant_id, service_id, resource_id) REFERENCES service_resources
    )""",
    """CREATE TABLE bookings (
        tenant_id uuid NOT NULL, id uuid NOT NULL, session_id uuid NOT NULL,
        service_id uuid NOT NULL, resource_id uuid NOT NULL, customer_id uuid NOT NULL,
        hold_id uuid NOT NULL, starts_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),
        timezone text NOT NULL, status text NOT NULL DEFAULT 'confirmed'
            CHECK (status IN ('confirmed', 'cancelled')),
        version integer NOT NULL DEFAULT 1 CHECK (version > 0),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, hold_id),
        FOREIGN KEY (tenant_id, session_id, hold_id) REFERENCES availability_holds (tenant_id, session_id, id),
        FOREIGN KEY (tenant_id, session_id, customer_id) REFERENCES customers (tenant_id, session_id, id),
        FOREIGN KEY (tenant_id, service_id, resource_id) REFERENCES service_resources,
        EXCLUDE USING gist (tenant_id WITH =, resource_id WITH =,
            tstzrange(starts_at, ends_at, '[)') WITH &&) WHERE (status = 'confirmed')
    )""",
    """CREATE TABLE booking_events (
        tenant_id uuid NOT NULL, id bigint GENERATED ALWAYS AS IDENTITY,
        booking_id uuid NOT NULL, kind text NOT NULL, actor_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id), FOREIGN KEY (tenant_id, booking_id) REFERENCES bookings
    )""",
    "CREATE INDEX availability_holds_resource ON availability_holds (tenant_id, resource_id, expires_at)",
    "CREATE INDEX bookings_session_order ON bookings (tenant_id, session_id, created_at DESC)",
    "CREATE INDEX bookings_tenant_order ON bookings (tenant_id, starts_at DESC, id DESC)",
)


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    for statement in SCHEMA:
        op.execute(statement)


def downgrade():
    for table in ("booking_events", "bookings", "availability_holds", "contact_consents", "customers",
                  "conversations", "public_sessions", "schedule_exceptions", "schedule_rules",
                  "service_resources", "resources"):
        op.drop_table(table)
