from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from .config import database_url


@lru_cache
def engine():
    return create_engine(database_url(), pool_pre_ping=True, pool_size=5, max_overflow=5,
                         connect_args={"connect_timeout": 5, "options": "-c statement_timeout=5000"})


def session():
    with Session(engine()) as db:
        yield db


def rows(db, statement: str, **params):
    return db.execute(text(statement), params).mappings()


def execute(db, statement: str, **params):
    return db.execute(text(statement), params)
