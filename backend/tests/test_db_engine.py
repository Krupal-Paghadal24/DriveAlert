from __future__ import annotations

from sqlalchemy import pool

import app.db as db_module
from app.config import load_settings
from tests.conftest import make_test_env


def test_postgres_engine_configures_pre_ping_timeout_and_recycle(monkeypatch):
    captured: dict = {}

    class DummyEngine:
        pass

    def fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return DummyEngine()

    monkeypatch.setattr(db_module, "create_engine", fake_create_engine)

    settings = load_settings(
        make_test_env(
            DATABASE_URL="postgresql://user:pass@ep-cool-host.neon.tech/neondb?sslmode=require",
            DB_CONNECT_TIMEOUT_SECONDS="15",
            DB_POOL_TIMEOUT_SECONDS="12",
            DB_POOL_RECYCLE_SECONDS="240",
        ),
        load_dotenv_files=False,
    )
    db_module.build_engine(settings)

    kwargs = captured["kwargs"]
    assert captured["url"].startswith("postgresql+psycopg://")
    assert kwargs["pool_pre_ping"] is True
    assert kwargs["pool_timeout"] == 12
    assert kwargs["pool_recycle"] == 240
    assert kwargs["connect_args"]["connect_timeout"] == 15


def test_sqlite_engine_uses_pre_ping_and_recycle():
    settings = load_settings(
        make_test_env(DATABASE_URL="sqlite:///:memory:", DB_POOL_RECYCLE_SECONDS="120"),
        load_dotenv_files=False,
    )
    engine = db_module.build_engine(settings)
    try:
        assert engine.pool._pre_ping is True
        assert engine.pool._recycle == 120
        assert isinstance(engine.pool, pool.Pool)
    finally:
        engine.dispose()
