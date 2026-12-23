import pytest

from nexus.db import engine, execute
from nexus.demo_maintenance import reset_demo, reset_seeded_data

from test_scheduling import start


def test_reset_refuses_non_demo_database_and_reseeds_disposable_fixture(client):
    with pytest.raises(RuntimeError, match="loopback nexus_demo"):
        reset_demo()
    _, _ = start(client)
    with engine().begin() as db:
        assert execute(db, "SELECT count(*) FROM public_sessions").scalar_one() > 0
        reset_seeded_data(db)
        assert execute(db, "SELECT count(*) FROM public_sessions").scalar_one() == 0
        assert execute(db, "SELECT count(*) FROM tenants").scalar_one() == 2
        assert execute(db, "SELECT count(*) FROM memberships").scalar_one() == 8
