"""Shared test setup.

Tests run against a real PostgreSQL database given by TEST_DATABASE_URL
(never the development or production database).
"""

import os

import pytest
from fastapi.testclient import TestClient

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    raise RuntimeError("Set TEST_DATABASE_URL to a dedicated test database before running tests")

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-real-use")


@pytest.fixture
def client() -> TestClient:
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c
