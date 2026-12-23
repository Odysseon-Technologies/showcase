from contextlib import nullcontext
import json
import os
from uuid import NAMESPACE_URL, uuid5

from .config import ROOT, demo_enabled
from .db import engine, execute
from .security import passwords
from .seed_schedule import seed_schedule
from .seed_knowledge import seed_knowledge

ROLES = ("admin", "supervisor", "operator", "viewer")


def stable_id(value: str):
    return uuid5(NAMESPACE_URL, f"https://nexus.example.test/{value}")


def workspaces():
    return json.loads((ROOT / "fixtures/workspaces.json").read_text(encoding="utf-8"))


def seed(connection=None):
    password = os.environ.get("DEMO_STAFF_PASSWORD", "")
    if not demo_enabled() or not 12 <= len(password) <= 128:
        raise RuntimeError("Seeding requires NEXUS_DEMO=1 and DEMO_STAFF_PASSWORD (12–128 characters)")
    transaction = engine().begin() if connection is None else nullcontext(connection)
    with transaction as db:
        for pack in workspaces():
            tenant = stable_id(pack["slug"])
            execute(db, """
                INSERT INTO tenants (id, slug, name, industry, timezone, is_demo)
                VALUES (:id, :slug, :name, :industry, :timezone, true) ON CONFLICT (id) DO NOTHING
            """, id=tenant, **pack)
            for role in ROLES:
                email = f"{role}.{pack['slug']}@example.test"
                user = stable_id(email)
                execute(db, """
                    INSERT INTO staff_users (id, email, password_hash)
                    VALUES (:id, :email, :password_hash) ON CONFLICT (id) DO NOTHING
                """, id=user, email=email, password_hash=passwords.hash(password))
                execute(db, """
                    INSERT INTO memberships (tenant_id, user_id, role)
                    VALUES (:tenant, :user_id, :role) ON CONFLICT (tenant_id, user_id) DO NOTHING
                """, tenant=tenant, user_id=user, role=role)
            for service in pack["services"]:
                execute(db, """
                    INSERT INTO services (tenant_id, id, slug, name, duration_minutes)
                    VALUES (:tenant, :id, :slug, :name, :duration_minutes) ON CONFLICT DO NOTHING
                """, tenant=tenant, id=stable_id(f"{pack['slug']}/{service['slug']}"), **service)
            seed_schedule(db, pack, tenant, stable_id)
            seed_knowledge(db, pack, tenant, stable_id)


if __name__ == "__main__":
    seed()
    print("Seeded synthetic auto and hospitality workspaces.")
