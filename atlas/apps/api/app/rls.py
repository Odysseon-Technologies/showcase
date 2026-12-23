"""Tenant isolation inside PostgreSQL, as a second wall behind the tenant filters in the code.

The API and its worker act as the role `atlas_app`, which owns nothing and sees only rows of the tenant named in the
transaction (see app.db.set_tenant). Without a tenant it sees no business rows at all. Migrations, seeding and tests
connect as the owner, to whom the policies do not apply.

A new table must be added here and `apply` called again in its migration. tests/test_rls.py fails when one is missing.
"""

from __future__ import annotations

from sqlalchemy import Connection, text

APP_ROLE = "atlas_app"

_TENANT = "(SELECT NULLIF(current_setting('app.tenant_id', true), '')::int)"
_LOGIN = "(SELECT NULLIF(current_setting('app.login_slug', true), ''))"
_WORKER = "(SELECT current_setting('app.worker', true) = 'on')"

OWN_TENANT_COLUMN = (
    "audit_event", "calendar_event", "dataset_version", "demand_observation", "export_record", "forecast_run", "import_batch",
    "inventory_policy", "inventory_snapshot", "job", "location", "membership", "purchase_order", "recommendation_run", "scenario",
    "sku", "sku_category", "supplier", "supplier_item", "unit_conversion",
)
# Rows that belong to a tenant through their parent, which has a policy of its own.
THROUGH_PARENT = {
    "approval": ("run_id", "recommendation_run"),
    "backtest_fold": ("run_id", "forecast_run"),
    "forecast_override": ("run_id", "forecast_run"),
    "forecast_point": ("run_id", "forecast_run"),
    "model_metric": ("run_id", "forecast_run"),
    "model_selection": ("run_id", "forecast_run"),
    "po_line": ("po_id", "purchase_order"),
    "recommendation_line": ("run_id", "recommendation_run"),
    "validation_error": ("batch_id", "import_batch"),
}
# Evidence: the application can add to these and read them, never change or remove a row.
APPEND_ONLY = ("approval", "audit_event", "export_record")


def _policies() -> dict[str, tuple[str, str]]:
    """For each table, which rows can be seen and which can be written."""
    rules = {}
    for table in OWN_TENANT_COLUMN:
        rules[table] = (f"tenant_id = {_TENANT}",) * 2
    for table, (column, parent) in THROUGH_PARENT.items():
        rules[table] = (f"EXISTS (SELECT 1 FROM {parent} p WHERE p.id = {table}.{column})",) * 2  # noqa: S608  fixed names from this file
    rules["job"] = (f"tenant_id = {_TENANT} OR {_WORKER}",) * 2  # the worker looks up a job before it knows the tenant
    # Sign-in must find a workspace before it has a tenant: it sees the one it names, never the list.
    rules["tenant"] = (f"id = {_TENANT} OR slug = {_LOGIN}", f"id = {_TENANT}")
    rules["app_user"] = ("EXISTS (SELECT 1 FROM membership m WHERE m.user_id = app_user.id)",) * 2
    return rules


def apply(connection: Connection) -> None:
    """Create the role, its rights and the policies. Safe to repeat; tables that do not exist yet are skipped."""

    def run(sql: str) -> None:
        connection.execute(text(sql))

    run(f"""DO $$ BEGIN CREATE ROLE {APP_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
            EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL; END $$""")
    run(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    run("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    run(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")

    def update(table: str, *columns: str) -> str:
        """Older migrations call this too, before the newer columns exist."""
        there = connection.scalars(text("SELECT attname::text FROM pg_attribute WHERE attrelid = to_regclass(:t) AND NOT attisdropped"), {"t": table})
        present = set(there)
        return "".join(f", UPDATE ({c})" for c in columns if c in present)

    existing = set(connection.scalars(text("SELECT tablename::text FROM pg_tables WHERE schemaname = 'public'")))
    for table, (visible, writable) in _policies().items():
        if table not in existing:
            continue
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"DROP POLICY IF EXISTS tenant_read ON {table}")
        run(f"DROP POLICY IF EXISTS tenant_write ON {table}")
        run(f"DROP POLICY IF EXISTS new_user ON {table}")
        run(f"CREATE POLICY tenant_read ON {table} FOR SELECT TO {APP_ROLE} USING ({visible})")
        run(f"CREATE POLICY tenant_write ON {table} FOR ALL TO {APP_ROLE} USING ({writable}) WITH CHECK ({writable})")
        run(f"REVOKE ALL ON {table} FROM {APP_ROLE}")
        if table == "tenant":
            rights = "SELECT" + update(table, "second_factor_required", "updated_at")
        elif table == "membership":  # nobody is moved to another workspace, and nobody is deleted
            rights = "SELECT, INSERT" + update(table, "role", "active")
        elif table == "app_user":
            # A new user has no membership yet, so no policy above lets the row in. It stays invisible until it has one.
            run(f"CREATE POLICY new_user ON {table} FOR INSERT TO {APP_ROLE} WITH CHECK (true)")
            rights = "SELECT, INSERT" + update(
                table, "password_hash", "session_version", "link_hash", "link_expires_at", "second_factor_secret", "second_factor_on",
                "second_factor_step", "recovery_hashes", "updated_at")
        else:
            rights = "SELECT, INSERT" if table in APPEND_ONLY else "SELECT, INSERT, UPDATE, DELETE"
        run(f"GRANT {rights} ON {table} TO {APP_ROLE}")


def remove(connection: Connection) -> None:
    """Undo `apply` in this database. The role stays: other databases on the server may use it."""
    for table in connection.scalars(text("SELECT tablename::text FROM pg_policies WHERE policyname = 'tenant_read'")).all():
        connection.execute(text(f"DROP POLICY IF EXISTS tenant_read ON {table}"))
        connection.execute(text(f"DROP POLICY IF EXISTS tenant_write ON {table}"))
        connection.execute(text(f"DROP POLICY IF EXISTS new_user ON {table}"))
        connection.execute(text(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY"))
    if connection.scalar(text("SELECT true FROM pg_roles WHERE rolname = :role"), {"role": APP_ROLE}):
        connection.execute(text(f"DROP OWNED BY {APP_ROLE}"))
