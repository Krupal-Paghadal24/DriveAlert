from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

# Ensure module-level app import in app.main succeeds during test collection
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-not-real")
os.environ.setdefault("STUDENT_EMAIL_REGEX", r"^202512\d{3}@dau\.ac\.in$")
os.environ.setdefault(
    "APPROVED_STUDENT_EMAILS",
    ",".join(f"202512{i:03d}@dau.ac.in" for i in range(1, 21)),
)
os.environ.setdefault("SPC_EMAILS", "spc@dau.ac.in")
os.environ.setdefault("ADMIN_EMAILS", "admin@dau.ac.in")

from app.config import Settings, load_settings
from app.models import Base


def make_test_env(**overrides: str) -> dict[str, str]:
    env = {
        "DATABASE_URL": "sqlite:///:memory:",
        "SESSION_SECRET": "super-secret-value-for-tests",
        "STUDENT_EMAIL_REGEX": r"^202512\d{3}@dau\.ac\.in$",
        "APPROVED_STUDENT_EMAILS": ",".join(f"202512{i:03d}@dau.ac.in" for i in range(1, 21)),
        "SPC_EMAILS": "spc@dau.ac.in",
        "ADMIN_EMAILS": "admin@dau.ac.in",
    }
    env.update(overrides)
    return env


@pytest.fixture
def test_settings() -> Settings:
    return load_settings(make_test_env(), load_dotenv_files=False)


@pytest.fixture
def db_session(tmp_path: Path):
    db_file = tmp_path / "test_models.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_fk_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
