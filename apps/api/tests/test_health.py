from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import get_db


def test_liveness_returns_ok(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"


def test_readiness_reaches_real_database(client):
    response = client.get("/api/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "up"}


def test_readiness_returns_503_when_database_is_down(client):
    # Point the request at a database port where nothing is listening.
    bad_engine = create_engine(
        "postgresql+psycopg://nobody:wrong@127.0.0.1:1/none", connect_args={"connect_timeout": 1}
    )
    bad_sessions = sessionmaker(bind=bad_engine)

    def broken_db():
        session = bad_sessions()
        try:
            yield session
        finally:
            session.close()

    client.app.dependency_overrides[get_db] = broken_db
    response = client.get("/api/health/ready")
    client.app.dependency_overrides.clear()

    assert response.status_code == 503
    body = response.json()
    assert body == {"status": "unavailable", "database": "down"}
    # No connection details leak to the caller.
    assert "127.0.0.1" not in response.text
