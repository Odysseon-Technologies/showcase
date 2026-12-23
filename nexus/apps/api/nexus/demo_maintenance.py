"""Explicit local-only synthetic demo maintenance."""
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from .config import database_url, demo_enabled
from .db import execute, rows
from .seed import ROLES, seed, stable_id, workspaces


def reset_seeded_data(db):
    packs = workspaces()
    expected_tenants = {stable_id(pack["slug"]) for pack in packs}
    expected_accounts = {f"{role}.{pack['slug']}@example.test" for pack in packs for role in ROLES}
    execute(db, "LOCK TABLE tenants, staff_users IN ACCESS EXCLUSIVE MODE")
    tenants = rows(db, "SELECT id,is_demo FROM tenants").all()
    if {tenant.id for tenant in tenants} != expected_tenants or not all(tenant.is_demo for tenant in tenants):
        raise RuntimeError("Demo reset refused because tenant contents differ from the synthetic seed")
    accounts = set(execute(db, "SELECT email FROM staff_users").scalars())
    if not accounts.issubset(expected_accounts):
        raise RuntimeError("Demo reset refused because the database contains a non-demo staff account")
    execute(db, "TRUNCATE tenants,staff_users,request_buckets RESTART IDENTITY CASCADE")
    seed(connection=db)


def reset_demo():
    target = make_url(database_url(migration=True))
    if not demo_enabled() or target.database != "nexus_demo" or target.host not in {"127.0.0.1","localhost","::1"}:
        raise RuntimeError("Demo reset requires NEXUS_DEMO=1 and a loopback nexus_demo database")
    database = create_engine(target, connect_args={"connect_timeout": 5})
    try:
        with database.begin() as db:
            reset_seeded_data(db)
    finally:
        database.dispose()
    print("Reset the synthetic demo and reseeded both workspaces.")


if __name__ == "__main__":
    reset_demo()
