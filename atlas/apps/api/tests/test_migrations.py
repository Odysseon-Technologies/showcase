"""A new server starts from an empty database, which no other test does: they build the tables from the models."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.db import settings

API_FOLDER = Path(__file__).resolve().parents[1]
NAME = "atlas_test_migrations"


@pytest.fixture
def empty():
    url = make_url(settings.owner_url)
    with psycopg.connect(url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False), autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {NAME}")
        yield url.set(database=NAME)
        c.execute(f"DROP DATABASE {NAME} WITH (FORCE)")


def test_an_empty_database_migrates_up_down_and_up_again(empty):
    environment = {**os.environ, "ATLAS_DATABASE_URL": empty.render_as_string(hide_password=False), "ATLAS_OWNER_DATABASE_URL": ""}
    for step in (["upgrade", "head"], ["check"], ["downgrade", "-1"], ["upgrade", "head"], ["check"], ["downgrade", "base"]):
        done = subprocess.run([sys.executable, "-m", "alembic", *step], cwd=API_FOLDER, env=environment, capture_output=True, text=True)
        assert done.returncode == 0, f"{step}: {done.stdout[-800:]}{done.stderr[-800:]}"
