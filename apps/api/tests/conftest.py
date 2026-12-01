"""Shared test setup.

Tests run against a real PostgreSQL database given by TEST_DATABASE_URL
(never the development or production database).
"""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    raise RuntimeError("Set TEST_DATABASE_URL to a dedicated test database before running tests")

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-real-use")


@pytest.fixture(scope="session")
def migrated_engine():
    """Rebuild the test database from the migrations once per test run."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def db(migrated_engine):
    """A session whose changes are all rolled back after the test."""
    from sqlalchemy.orm import Session

    connection = migrated_engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def make_user(db):
    from app.modules.identity.models import User

    def _make(email: str, name: str = "Test User") -> User:
        user = User(email=email, full_name=name)
        db.add(user)
        db.flush()
        return user

    return _make


@pytest.fixture
def client() -> TestClient:
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c
