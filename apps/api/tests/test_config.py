import pytest
from pydantic import ValidationError

from app.core.config import Settings

PG = "postgresql+psycopg://u:p@localhost:5432/db"


def make(**overrides):
    values = {"database_url": PG, "secret_key": "x" * 40, "environment": "development"}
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
    config.get_settings.cache_clear()
    try:
        app = create_app()
        assert app.docs_url is None
        assert app.openapi_url is None
    finally:
        config.get_settings.cache_clear()
