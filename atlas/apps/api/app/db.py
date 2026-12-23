from __future__ import annotations

from sqlalchemy import Connection, MetaData, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import Settings
from app.rls import APP_ROLE


settings = Settings()

# Naming convention for constraints to ensure consistent, predictable names
# across environments and to support Alembic autogenerate.
convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=convention)


class Base(DeclarativeBase):
    """Base class for all ORM models."""

    metadata = metadata


# The owner: migrations, seeding and tests. The API must not use it, because tenant policies do not apply to an owner.
engine = create_engine(settings.owner_url, pool_pre_ping=True)
session_factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

# The API and its worker. Whoever the URL signs in as, every connection acts as the restricted role.
# In production the URL signs in as that role, so no start-up option is needed, which connection poolers often refuse.
_as_app = {} if make_url(settings.database_url).username == APP_ROLE else {"options": f"-c role={APP_ROLE}"}
CONNECTIONS = 20  # requests that use the database at the same time; fewer than the 40 threads, see app.api.deps.get_db
app_engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args=_as_app,
                           pool_size=CONNECTIONS, max_overflow=10)  # the rest is for the forecast worker and health checks
app_session_factory = sessionmaker(bind=app_engine, expire_on_commit=False, autoflush=False)

STATEMENT_TIMEOUT = "60s"  # one statement; no request or job comes near it, so only a runaway query is stopped

_SCOPE = text("SELECT set_config('app.tenant_id', :tenant, true), set_config('app.worker', :worker, true), "
              "set_config('app.login_slug', :slug, true), set_config('statement_timeout', :timeout, true)")


def _scope(session: Session, connection: Connection) -> None:
    info = session.info
    connection.execute(_SCOPE, {"tenant": str(info.get("tenant_id", "")), "worker": "on" if info.get("worker") else "off",
                                "slug": info.get("login_slug", ""), "timeout": STATEMENT_TIMEOUT})


@event.listens_for(app_session_factory, "after_begin")
def _scope_transaction(session: Session, _: object, connection: Connection) -> None:
    _scope(session, connection)  # the setting ends with the transaction, so a pooled connection never carries it over


def set_tenant(session: Session, tenant_id: int) -> None:
    """Limit this session to one tenant, for the current transaction and all later ones."""
    session.info["tenant_id"] = int(tenant_id)
    if session.in_transaction():
        _scope(session, session.connection())


def set_login(session: Session, slug: str) -> None:
    """Let this session see the one workspace that a sign-in names."""
    session.info["login_slug"] = slug.replace("\0", "")
    if session.in_transaction():
        _scope(session, session.connection())


def refuse_superuser() -> None:
    """Outside dev and test, the API must sign in to the database as a user who could not lift its own limits."""
    if settings.relaxed:
        return
    with app_engine.connect() as connection:
        if connection.scalar(text(
            "SELECT rolsuper OR rolbypassrls OR EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' "
            "AND pg_has_role(session_user, tableowner, 'MEMBER')) FROM pg_roles WHERE rolname = session_user"
        )):
            raise RuntimeError("ATLAS_DATABASE_URL signs in as a superuser or as the owner of the tables. Use the atlas_app role.")
