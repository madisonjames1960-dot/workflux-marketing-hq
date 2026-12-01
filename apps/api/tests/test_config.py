import pytest
from pydantic import ValidationError

from app.core.config import Settings

PG = "postgresql+psycopg://u:p@localhost:5432/db"


KEY = "dGVzdC1vbmx5LWtleS0zMi1ieXRlcy1sb25nLSEhISE="
PROD_EMAIL = {
    "email_backend": "resend",
    "resend_api_key": "re_test_not_real",
    "email_from": "Workflux Marketing HQ <no-reply@workfluxhq.site>",
    "app_base_url": "https://app.workfluxhq.site",
}


def make(**overrides):
    values = {
        "database_url": PG,
        "secret_key": "x" * 40,
        "environment": "development",
        "data_encryption_key": KEY,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_development_settings_load():
    s = make(cors_origins="http://localhost:3000, http://localhost:3001")
    assert s.cors_origin_list == ["http://localhost:3000", "http://localhost:3001"]


def test_rejects_non_postgres_database():
    with pytest.raises(ValidationError):
        make(database_url="sqlite:///local.db")


@pytest.mark.parametrize("env", ["staging", "production"])
def test_short_secret_rejected_outside_development(env):
    with pytest.raises(ValidationError):
        make(environment=env, secret_key="short-but-16-chars")


@pytest.mark.parametrize("env", ["staging", "production"])
def test_debug_rejected_outside_development(env):
    with pytest.raises(ValidationError):
        make(environment=env, debug=True)


def test_wildcard_cors_rejected_in_production():
    with pytest.raises(ValidationError):
        make(environment="production", cors_origins="*")


def test_production_hides_api_docs(monkeypatch):
    from app.core import config
    from app.main import create_app

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "y" * 48)
    monkeypatch.setenv("EMAIL_BACKEND", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_not_real")
    monkeypatch.setenv("EMAIL_FROM", "Workflux Marketing HQ <no-reply@workfluxhq.site>")
    monkeypatch.setenv("APP_BASE_URL", "https://app.workfluxhq.site")
    config.get_settings.cache_clear()
    try:
        app = create_app()
        assert app.docs_url is None
        assert app.openapi_url is None
    finally:
        config.get_settings.cache_clear()


def test_production_settings_load_when_complete():
    s = make(environment="production", **PROD_EMAIL)
    assert s.email_backend == "resend"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("email_backend", "console"),
        ("resend_api_key", ""),
        ("resend_api_key", "not-a-resend-key"),
        ("app_base_url", "http://insecure.example"),
        ("email_from", "Test <no-reply@example.com>"),
    ],
)
def test_production_refuses_missing_or_unsafe_email_settings(field, value):
    with pytest.raises(ValidationError):
        make(environment="production", **(PROD_EMAIL | {field: value}))


def test_bad_encryption_key_refused():
    with pytest.raises(ValidationError):
        make(data_encryption_key="bm90LTMyLWJ5dGVzLWxvbmctYXQtYWxsLW5vcGUtbm9wZQ==")
