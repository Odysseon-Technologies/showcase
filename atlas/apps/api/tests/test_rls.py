"""The database itself keeps tenants apart, even when a query forgets its tenant filter."""
from __future__ import annotations

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app import rls
from app.db import Base, app_session_factory, set_login, set_tenant
from app.models import AuditEvent, Job, Membership, Sku, Tenant, User


@pytest.fixture
def two(db, workspace):
    return workspace("a"), workspace("b")


@pytest.fixture
def session(db):
    with app_session_factory() as s:
        yield s
        s.rollback()


def test_every_table_has_a_policy(db):
    assert set(Base.metadata.tables) == set(rls._policies())
    off = db.scalars(text("SELECT relname::text FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace "
                          "AND NOT relrowsecurity AND relname <> 'alembic_version'")).all()
    assert off == []


def test_a_query_without_a_filter_sees_one_tenant_only(two, session):
    a, b = two
    assert session.scalars(select(Sku)).all() == []  # no tenant set: nothing
    set_tenant(session, a.tenant_id)
    assert session.scalars(select(Sku.tenant_id)).all() == [a.tenant_id]
    assert session.scalars(select(User.id)).all() == [a.user_id]
    session.commit()  # the limit holds in the next transaction
    assert session.scalars(select(Membership.tenant_id)).all() == [a.tenant_id]


def test_other_tenants_rows_cannot_be_written(two, session):
    a, b = two
    set_tenant(session, a.tenant_id)
    assert session.execute(update(Sku).values(name="changed")).rowcount == 1
    assert session.execute(delete(Sku).where(Sku.id == b.sku_id)).rowcount == 0
    session.add(Sku(tenant_id=b.tenant_id, code="PLANTED", name="x", category="x", unit="unit"))
    with pytest.raises(ProgrammingError, match="row-level security"):
        session.flush()


def test_a_pooled_connection_forgets_the_tenant(two):
    a, _ = two
    for _ in range(5):
        with app_session_factory() as first:
            set_tenant(first, a.tenant_id)
            assert first.scalar(select(func.count()).select_from(Sku)) == 1
            first.commit()
        with app_session_factory() as second:
            assert second.scalar(select(func.count()).select_from(Sku)) == 0


@pytest.mark.parametrize("sql", [
    "UPDATE audit_event SET action = 'x'", "DELETE FROM audit_event", "DELETE FROM approval", "UPDATE export_record SET checksum = 'x'",
    "UPDATE membership SET tenant_id = 1", "UPDATE membership SET user_id = 1", "DELETE FROM membership",
    "DELETE FROM app_user", "UPDATE app_user SET email = 'x'", "DELETE FROM tenant", "UPDATE tenant SET slug = 'x'",
    "CREATE TABLE extra (id int)", "ALTER TABLE sku DISABLE ROW LEVEL SECURITY", "DROP TABLE sku", "SET ROLE pg_read_server_files",
    "COPY sku TO PROGRAM 'cat'",
])
def test_the_application_role_has_no_such_right(two, session, sql):
    set_tenant(session, two[0].tenant_id)
    if sql.startswith("SET ROLE"):
        session.execute(text("RESET ROLE"))  # returns to the restricted role, not to the owner
        assert session.scalar(text("SELECT current_user")) == rls.APP_ROLE
        return
    with pytest.raises(DBAPIError, match="permission denied|must be owner"):
        session.execute(text(sql))


def test_audit_events_can_be_added_and_read(two, session):
    a, _ = two
    set_tenant(session, a.tenant_id)
    session.add(AuditEvent(tenant_id=a.tenant_id, actor_user_id=a.user_id, action="t", entity="t", entity_id="1", detail={}))
    session.flush()
    assert session.scalar(select(func.count()).select_from(AuditEvent)) == 1


def test_the_worker_sees_jobs_but_no_business_data(db, two):
    a, b = two
    db.add_all([Job(tenant_id=t.tenant_id, kind="forecast", created_by_user_id=t.user_id) for t in two])
    db.commit()
    with app_session_factory(info={"worker": True}) as worker:
        assert set(worker.scalars(select(Job.tenant_id))) == {a.tenant_id, b.tenant_id}
        assert worker.scalars(select(Sku)).all() == []
    assert db.scalar(select(func.count()).select_from(Tenant)) == 2


def test_the_list_of_workspaces_is_hidden(two, session):
    a, b = two
    assert session.scalars(select(Tenant.slug)).all() == []
    set_login(session, "b")
    assert session.scalars(select(Tenant.slug)).all() == ["b"]  # sign-in sees the one it names
    session.commit()
    set_login(session, "")
    set_tenant(session, a.tenant_id)
    assert session.scalars(select(Tenant.slug)).all() == ["a"]
