from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.main import create_app


def test_health_returns_200_when_database_reachable(test_settings):
    app = create_app(test_settings)
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_returns_503_without_secrets_when_database_unreachable(test_settings):
    app = create_app(test_settings)
    original_engine = app.state.engine

    class FailingEngine:
        def connect(self):
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("connection failed for password=my-secret-db-pw"),
            )

        def dispose(self):
            return None

    app.state.engine = FailingEngine()
    try:
        with TestClient(app) as client:
            response = client.get("/health")
    finally:
        original_engine.dispose()

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unreachable"}
    body = response.text
    assert "Traceback" not in body
    assert "my-secret-db-pw" not in body


def test_unhandled_exception_does_not_expose_stack_trace(test_settings):
    app = create_app(test_settings)

    @app.get("/boom")
    def boom():
        raise RuntimeError("sensitive internal detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "sensitive internal detail" not in response.text
    assert "Traceback" not in response.text
