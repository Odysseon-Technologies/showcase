"""Give the restricted database role its own password, so that the API never needs the owner's. Run after migrations.

Connects as the owner (ATLAS_OWNER_DATABASE_URL). The password comes from ATLAS_APP_DB_PASSWORD and is never printed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.rls import APP_ROLE  # noqa: E402


def main() -> None:
    password = os.environ.get("ATLAS_APP_DB_PASSWORD", "")
    if not password or (settings.env not in ("dev", "test") and len(password) < 16):
        sys.exit("Set ATLAS_APP_DB_PASSWORD (16 characters or more outside dev and test).")
    with psycopg.connect(settings.owner_url.replace("+psycopg", "", 1)) as connection:
        # Hashed here, so the plain password reaches neither the server log nor its statistics.
        hashed = connection.pgconn.encrypt_password(password.encode(), APP_ROLE.encode(), b"scram-sha-256").decode()
        connection.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(APP_ROLE), sql.Literal(hashed)))
    print(f"{APP_ROLE} can sign in.")


if __name__ == "__main__":
    main()
