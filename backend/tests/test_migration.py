from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.config import ConfigError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {"users", "login_codes", "drives", "applications", "reminders"}


def _make_alembic_config(db_url: str | None) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url or "")
    return cfg


def test_alembic_upgrade_downgrade_upgrade(tmp_path: Path):
    db_path = tmp_path / "migration_test.db"
    db_url = f"sqlite:///{db_path}"
    cfg = _make_alembic_config(db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url, future=True)
    try:
        tables = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES.issubset(tables)
    finally:
        engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(db_url, future=True)
    try:
        tables = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES.isdisjoint(tables)
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_engine(db_url, future=True)
    try:
        inspector = inspect(engine)
        assert EXPECTED_TABLES.issubset(set(inspector.get_table_names()))
        # Verify key indexes and unique constraints exist
        app_uniques = inspector.get_unique_constraints("applications")
        assert any(set(u["column_names"]) == {"user_id", "drive_id"} for u in app_uniques)

        rem_uniques = inspector.get_unique_constraints("reminders")
        assert any(
            set(u["column_names"]) == {"user_id", "drive_id", "deadline_at"}
            for u in rem_uniques
        )

        rem_indexes = {idx["name"] for idx in inspector.get_indexes("reminders")}
        assert "ix_reminders_status_deadline_at" in rem_indexes
    finally:
        engine.dispose()


def test_alembic_fails_when_database_url_missing(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr("app.config._load_env_files", lambda: None)
    cfg = _make_alembic_config(None)

    with pytest.raises(ConfigError) as exc_info:
        command.upgrade(cfg, "head")
    assert "DATABASE_URL" in str(exc_info.value)
