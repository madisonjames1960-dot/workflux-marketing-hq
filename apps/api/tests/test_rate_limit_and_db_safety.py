"""Rate limits stored in PostgreSQL (no Redis), DB-login safety check, connection strings."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import text

from app.core import config, rate_limit
from app.core.config import normalise_database_url
from app.core.database import UnsafeDatabaseRole, check_role_is_restricted


@pytest.fixture
def db_backend(monkeypatch):
    """Use the PostgreSQL rate limiter for this test."""
    monkeypatch.setenv("REDIS_URL", "")
    config.get_settings.cache_clear()
    rate_limit.clear_all()
    yield
    rate_limit.clear_all()
    config.get_settings.cache_clear()


def test_database_limiter_blocks_after_limit(db_backend):
    assert not rate_limit.using_redis()
    for _ in range(3):
        rate_limit.hit("t", "a@b.ng", limit=3, window_seconds=60)
    with pytest.raises(rate_limit.RateLimited) as exc:
        rate_limit.hit("t", "a@b.ng", limit=3, window_seconds=60)
    assert 1 <= exc.value.retry_after <= 60
    # Other people are not affected.
    rate_limit.hit("t", "other@b.ng", limit=3, window_seconds=60)


def test_database_limiter_reset_and_window_expiry(db_backend, migrated_engine):
    for _ in range(2):
        rate_limit.hit("t", "x", limit=2, window_seconds=60)
    rate_limit.reset("t", "x")
    rate_limit.hit("t", "x", limit=2, window_seconds=60)  # counting starts again
    with migrated_engine.begin() as conn:
        conn.execute(text("UPDATE rate_limits SET window_ends = now() - interval '1 second'"))
    for _ in range(2):  # expired window: fresh count
        rate_limit.hit("t", "x", limit=2, window_seconds=60)


def test_counts_survive_a_rolled_back_request(db_backend, db):
    """A failed request (rolled back) must not undo its attempt being counted."""
    rate_limit.hit("t", "y", limit=1, window_seconds=60)
    db.rollback()
    with pytest.raises(rate_limit.RateLimited):
        rate_limit.hit("t", "y", limit=1, window_seconds=60)


def test_keys_do_not_store_emails(db_backend, migrated_engine):
    rate_limit.hit("login:email", "secret.person@acme.ng", limit=5, window_seconds=60)
    with migrated_engine.connect() as conn:
        keys = conn.execute(text("SELECT key FROM rate_limits")).scalars().all()
    assert keys and not any("acme" in k or "secret" in k for k in keys)


def test_login_rate_limit_works_without_redis(db_backend, api):
    api.post(
        "/api/auth/register",
        json={
            "email": "rl@acme.ng",
            "password": "Rate-Limit-Pass-1",
            "full_name": "Rate Test",
            "organization_name": "RL Co",
        },
    )
    api.cookies.clear()
    bad = {"email": "rl@acme.ng", "password": "Wrong-pass-123"}
    codes = [api.post("/api/auth/login", json=bad).status_code for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429


# --- Database login safety -------------------------------------------------------------


def test_restricted_test_login_passes_the_check(migrated_engine):
    check_role_is_restricted(migrated_engine)  # wmhq_app: no superuser, no BYPASSRLS


@pytest.mark.parametrize(("sup", "bypass"), [(True, False), (False, True)])
def test_unsafe_login_is_refused(sup, bypass):
    conn = MagicMock()
    conn.execute.side_effect = [
        MagicMock(one=lambda: SimpleNamespace(super=sup, bypass=bypass)),
        MagicMock(scalar_one=lambda: "neondb_owner"),
    ]
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value = conn
    with pytest.raises(UnsafeDatabaseRole, match="neondb_owner"):
        check_role_is_restricted(engine)


def test_staging_app_refuses_to_start_with_unsafe_login(monkeypatch):
    from fastapi.testclient import TestClient

    import app.core.database as database
    from app.main import create_app

    def unsafe(engine):
        raise UnsafeDatabaseRole("Database login 'neondb_owner' can skip Row-Level Security")

    monkeypatch.setattr(database, "check_role_is_restricted", unsafe)
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("SECRET_KEY", "s" * 40)
    monkeypatch.setenv("EMAIL_BACKEND", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_not_real")
    monkeypatch.setenv("EMAIL_FROM", "Workflux Marketing HQ <no-reply@workfluxhq.site>")
    monkeypatch.setenv("APP_BASE_URL", "https://staging.example.org")
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", "b")
    monkeypatch.setenv("S3_ENDPOINT_URL", "https://acc.r2.cloudflarestorage.com")
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "k")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "s")
    config.get_settings.cache_clear()
    try:
        with pytest.raises(UnsafeDatabaseRole):
            with TestClient(create_app()):
                pass
    finally:
        config.get_settings.cache_clear()


# --- Connection strings ------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@ep-cool-1.eu-central-1.aws.neon.tech/neondb?sslmode=require",
        "postgres://u:p@host/db",
        "postgresql+psycopg://u:p@host/db",
    ],
)
def test_connection_strings_from_providers_are_accepted(url):
    assert normalise_database_url(url).startswith("postgresql+psycopg://")


def test_non_postgres_url_refused():
    with pytest.raises(ValueError):
        normalise_database_url("mysql://u:p@host/db")
