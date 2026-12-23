"""Create the prism database and the limited user the application signs in with."""

import os

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

owner, app = make_url(os.environ["PRISM_OWNER_DATABASE_URL"]), make_url(os.environ["PRISM_DATABASE_URL"])
with psycopg.connect(host=owner.host, port=owner.port, user=owner.username, password=owner.password,
                     dbname="postgres", autocommit=True) as db:
    exists = db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [app.username]).fetchone()
    db.execute(sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
        sql.SQL("ALTER" if exists else "CREATE"), sql.Identifier(app.username), sql.Literal(app.password)))
    if not db.execute("SELECT 1 FROM pg_database WHERE datname = %s", [owner.database]).fetchone():
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(owner.database)))
print("Database ready.")
