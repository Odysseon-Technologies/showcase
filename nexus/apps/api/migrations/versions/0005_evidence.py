"""Tenant-scoped action telemetry and behavioural evaluation runs."""
from alembic import op

revision = "0005_evidence"
down_revision = "0004_operations"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE tool_calls (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE, id bigint GENERATED ALWAYS AS IDENTITY,
        action text NOT NULL, outcome text NOT NULL, latency_ms integer NOT NULL CHECK (latency_ms >= 0),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,id))""")
    op.execute("""CREATE TABLE evaluation_runs (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE, id uuid NOT NULL,
        model text NOT NULL, provider text NOT NULL, prompt_version text NOT NULL,
        case_checksum char(64) NOT NULL, report jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,id))""")
    for table in ("tool_calls", "evaluation_runs", "usage_events", "audit_events"):
        op.execute(f"CREATE INDEX {table}_period ON {table} (tenant_id,created_at DESC)")


def downgrade():
    op.drop_index("audit_events_period", table_name="audit_events")
    op.drop_index("usage_events_period", table_name="usage_events")
    op.drop_table("evaluation_runs")
    op.drop_table("tool_calls")
