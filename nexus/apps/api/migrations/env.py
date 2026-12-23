from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from nexus.config import database_url


def run_migrations():
    engine = create_engine(database_url(migration=True), poolclass=NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("NEXUS migrations require PostgreSQL")
run_migrations()
