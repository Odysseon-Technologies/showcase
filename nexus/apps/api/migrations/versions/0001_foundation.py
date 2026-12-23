"""Tenant identities, staff sessions and authenticated service catalogue."""
from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = (
    """CREATE TABLE tenants (
        id uuid PRIMARY KEY, slug text UNIQUE NOT NULL, name text NOT NULL,
        industry text NOT NULL, timezone text NOT NULL, is_demo boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE staff_users (
        id uuid PRIMARY KEY, email text UNIQUE NOT NULL, password_hash text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE memberships (
        tenant_id uuid REFERENCES tenants ON DELETE CASCADE,
        user_id uuid REFERENCES staff_users ON DELETE CASCADE,
        role text NOT NULL CHECK (role IN ('admin', 'supervisor', 'operator', 'viewer')),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, user_id)
    )""",
    """CREATE TABLE staff_sessions (
        token_hash char(64) PRIMARY KEY, tenant_id uuid NOT NULL, user_id uuid NOT NULL,
        expires_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id, user_id) REFERENCES memberships ON DELETE CASCADE
    )""",
    """CREATE TABLE services (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE, id uuid NOT NULL,
        slug text NOT NULL, name text NOT NULL, duration_minutes integer NOT NULL
            CHECK (duration_minutes BETWEEN 5 AND 480),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, slug)
    )""",
    """CREATE TABLE audit_events (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE,
        id bigint GENERATED ALWAYS AS IDENTITY, kind text NOT NULL,
        subject_id uuid NOT NULL, actor_kind text NOT NULL, actor_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, id)
    )""",
    """CREATE TABLE request_buckets (
        scope text NOT NULL, key_hash char(64) NOT NULL, minute bigint NOT NULL,
        hits integer NOT NULL CHECK (hits > 0), PRIMARY KEY (scope, key_hash, minute)
    )""",
    "CREATE INDEX request_buckets_minute ON request_buckets (minute)",
    "CREATE INDEX staff_sessions_expiry ON staff_sessions (expires_at)",
)


def upgrade():
    for statement in SCHEMA:
        op.execute(statement)


def downgrade():
    for table in ("request_buckets", "audit_events", "services", "staff_sessions", "memberships", "staff_users", "tenants"):
        op.drop_table(table)
