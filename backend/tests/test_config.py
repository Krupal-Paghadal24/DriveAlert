from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from app.config import ConfigError, load_settings, normalize_database_url
from tests.conftest import make_test_env


def test_load_settings_without_brevo_vars_succeeds():
    settings = load_settings(make_test_env(), load_dotenv_files=False)
    assert settings.brevo_api_key is None
    assert settings.brevo_sender_email is None
    assert settings.db_connect_timeout_seconds == 10
    assert settings.db_pool_timeout_seconds == 10
    assert settings.db_pool_recycle_seconds == 300


def test_normalizes_spc_and_admin_email_lists():
    env = make_test_env(
        SPC_EMAILS="  SPC1@DAU.AC.IN , , spc2@dau.ac.in  ",
        ADMIN_EMAILS=" Admin@DAU.ac.in ",
        BREVO_SENDER_EMAIL="  NoReply@DAU.AC.IN ",
    )
    settings = load_settings(env, load_dotenv_files=False)
    assert settings.spc_emails == frozenset({"spc1@dau.ac.in", "spc2@dau.ac.in"})
    assert settings.admin_emails == frozenset({"admin@dau.ac.in"})
    assert settings.brevo_sender_email == "noreply@dau.ac.in"


def test_empty_spc_and_admin_lists_allowed_when_present():
    env = make_test_env(SPC_EMAILS="", ADMIN_EMAILS="   ")
    settings = load_settings(env, load_dotenv_files=False)
    assert settings.spc_emails == frozenset()
    assert settings.admin_emails == frozenset()


@pytest.mark.parametrize(
    "var_name",
    [
        "DATABASE_URL",
        "SESSION_SECRET",
        "STUDENT_EMAIL_REGEX",
        "APPROVED_STUDENT_EMAILS",
        "SPC_EMAILS",
        "ADMIN_EMAILS",
    ],
)
def test_missing_required_env_var_raises(var_name: str):
    env = make_test_env()
    del env[var_name]
    with pytest.raises(ConfigError) as exc_info:
        load_settings(env, load_dotenv_files=False)
    assert var_name in str(exc_info.value)
    assert env.get("SESSION_SECRET", "SENTINEL") not in str(exc_info.value)


@pytest.mark.parametrize(
    "var_name",
    ["DATABASE_URL", "SESSION_SECRET", "STUDENT_EMAIL_REGEX", "APPROVED_STUDENT_EMAILS"],
)
def test_blank_required_env_var_raises(var_name: str):
    env = make_test_env(**{var_name: "   "})
    with pytest.raises(ConfigError) as exc_info:
        load_settings(env, load_dotenv_files=False)
    assert var_name in str(exc_info.value)


def test_empty_approved_student_list_items_raises():
    env = make_test_env(APPROVED_STUDENT_EMAILS=" , , ")
    with pytest.raises(ConfigError) as exc_info:
        load_settings(env, load_dotenv_files=False)
    assert "APPROVED_STUDENT_EMAILS" in str(exc_info.value)


@pytest.mark.parametrize("role_var", ["SPC_EMAILS", "ADMIN_EMAILS"])
def test_overlapping_approved_student_and_manager_email_raises(role_var: str):
    env = make_test_env(
        APPROVED_STUDENT_EMAILS="202512001@dau.ac.in,202512002@dau.ac.in",
        **{role_var: "202512002@dau.ac.in"},
    )
    with pytest.raises(ConfigError) as exc_info:
        load_settings(env, load_dotenv_files=False)
    assert "APPROVED_STUDENT_EMAILS" in str(exc_info.value)


def test_login_daily_reserve_cannot_exceed_global_cap():
    env = make_test_env(GLOBAL_DAILY_EMAIL_CAP="50", LOGIN_DAILY_RESERVE="51")
    with pytest.raises(ConfigError) as exc_info:
        load_settings(env, load_dotenv_files=False)
    assert "LOGIN_DAILY_RESERVE" in str(exc_info.value)


def test_env_example_excludes_open_testing_comment_and_vite_api_url():
    repo_root = Path(__file__).resolve().parents[2]
    content = (repo_root / ".env.example").read_text(encoding="utf-8")
    assert "open testing" not in content.lower()
    assert "VITE_API_URL" not in content
    assert "APPROVED_STUDENT_EMAILS=" in content


def test_invalid_student_email_regex_raises():
    env = make_test_env(STUDENT_EMAIL_REGEX="[unclosed")
    with pytest.raises(ConfigError) as exc_info:
        load_settings(env, load_dotenv_files=False)
    assert "STUDENT_EMAIL_REGEX" in str(exc_info.value)
    assert "[unclosed" not in str(exc_info.value)


@pytest.mark.parametrize("bad_value", ["0", "-5", "abc"])
def test_invalid_db_timeout_raises(bad_value: str):
    env = make_test_env(DB_CONNECT_TIMEOUT_SECONDS=bad_value)
    with pytest.raises(ConfigError) as exc_info:
        load_settings(env, load_dotenv_files=False)
    assert "DB_CONNECT_TIMEOUT_SECONDS" in str(exc_info.value)


def test_secrets_hidden_from_repr():
    env = make_test_env(
        DATABASE_URL="postgresql://alice:top-secret-pw@db.example.com/drivealert",
        SESSION_SECRET="ultra-secret-session-key",
        BREVO_API_KEY="xkeysib-super-secret",
    )
    settings = load_settings(env, load_dotenv_files=False)
    rendered = repr(settings)
    assert "top-secret-pw" not in rendered
    assert "ultra-secret-session-key" not in rendered
    assert "xkeysib-super-secret" not in rendered


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgres://u:p@host/db?sslmode=require",
            "postgresql+psycopg://u:p@host/db?sslmode=require",
        ),
        (
            "postgresql://u:p@host/db?sslmode=require",
            "postgresql+psycopg://u:p@host/db?sslmode=require",
        ),
        (
            "postgresql+psycopg://u:p@host/db",
            "postgresql+psycopg://u:p@host/db",
        ),
        ("sqlite:///:memory:", "sqlite:///:memory:"),
    ],
)
def test_normalize_database_url(raw: str, expected: str):
    assert normalize_database_url(raw) == expected


def test_app_refuses_to_start_when_secret_missing(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    import app.main as app_main

    monkeypatch.setattr("app.config._load_env_files", lambda: None)
    with pytest.raises(ConfigError) as exc_info:
        importlib.reload(app_main)
    assert "SESSION_SECRET" in str(exc_info.value)

    # Restore valid env and reload so module state stays clean for other tests.
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-not-real")
    importlib.reload(app_main)
