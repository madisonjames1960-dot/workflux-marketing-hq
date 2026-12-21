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
# Fixed, test-only encryption key (32 bytes, base64). Never used outside tests.
os.environ.setdefault("DATA_ENCRYPTION_KEY", "dGVzdC1vbmx5LWtleS0zMi1ieXRlcy1sb25nLSEhISE=")
# Redis database 15 is reserved for tests and wiped before each test.
# Older tests cover billing and open sign-up; test_approval.py switches these for its checks.
os.environ["BILLING_ENABLED"] = "true"
os.environ["SIGNUP_APPROVAL_REQUIRED"] = "false"
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["STORAGE_BACKEND"] = "memory"
os.environ["APP_BASE_URL"] = "http://testserver-web"
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")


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


@pytest.fixture(autouse=True)
def clean_rate_limits(migrated_engine):
    from app.core.rate_limit import clear_all

    clear_all()
    yield


@pytest.fixture
def client() -> TestClient:
    """App client without a database (health checks)."""
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def api(db):
    """App client whose requests use the test transaction (rolled back afterwards).

    Each request starts with a clean tenant context, like a fresh request in production.
    """
    from app.core.database import get_db
    from app.core.tenancy import clear_tenant_context
    from app.main import create_app

    app = create_app()

    def test_db():
        db.info.clear()
        clear_tenant_context(db)
        yield db

    from app.modules.email import service as email_service

    app.dependency_overrides[get_db] = test_db
    email_service.DELIVERY_SESSION_OVERRIDE = db
    try:
        with TestClient(app, base_url="http://testserver") as c:
            yield c
    finally:
        email_service.DELIVERY_SESSION_OVERRIDE = None


@pytest.fixture(autouse=True)
def outbox():
    """Emails 'sent' during a test (memory backend)."""
    from app.modules.email.service import MEMORY_OUTBOX

    MEMORY_OUTBOX.clear()
    yield MEMORY_OUTBOX
    MEMORY_OUTBOX.clear()


def last_link(outbox, to: str, kind: str) -> str:
    """The token from the newest email of this kind sent to this address."""
    from urllib.parse import parse_qs, urlparse

    for msg in reversed(outbox):
        if msg.to.lower() == to.lower() and kind in msg.links:
            return parse_qs(urlparse(msg.links[kind]).query)["token"][0]
    raise AssertionError(f"No {kind} email to {to}")


def confirm_email(api, outbox, to: str) -> None:
    token = last_link(outbox, to, "verify")
    r = api.post("/api/auth/verify-email", json={"token": token})
    assert r.status_code == 200, r.text


def emailed_code(outbox, to: str) -> str:
    """The 6-digit two-step login code from the newest code email sent to this address."""
    import re

    for msg in reversed(outbox):
        if msg.to == to and msg.template == "login_code":
            return re.search(r"\b(\d{6})\b", msg.subject).group(1)
    raise AssertionError(f"no code email to {to}")
