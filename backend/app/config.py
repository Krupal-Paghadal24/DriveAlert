from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class ConfigError(ValueError):
    """Raised when required environment variables are missing or invalid."""


def normalize_email(value: str) -> str:
    return value.strip().lower()


def parse_email_list(raw: str) -> frozenset[str]:
    return frozenset(
        normalize_email(item) for item in raw.split(",") if item.strip()
    )


def parse_origins(raw: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def normalize_database_url(url: str) -> str:
    cleaned = url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def _parse_positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Environment variable {name} must be a positive integer") from exc
    if value <= 0:
        raise ConfigError(f"Environment variable {name} must be a positive integer")
    return value


def _parse_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"Environment variable {name} must be true or false")


def _load_env_files() -> None:
    # Load repo root .env and backend/.env without overriding real environment variables.
    load_dotenv(REPO_ROOT / ".env", override=False)
    load_dotenv(BACKEND_ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    session_secret: str = field(repr=False)
    student_email_regex: str
    spc_emails: frozenset[str]
    admin_emails: frozenset[str]
    brevo_api_key: str | None = field(default=None, repr=False)
    brevo_sender_email: str | None = None
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)
    db_connect_timeout_seconds: int = 10
    db_pool_timeout_seconds: int = 10
    db_pool_recycle_seconds: int = 300
    session_ttl_hours: int = 168
    login_code_ttl_minutes: int = 10
    login_code_max_attempts: int = 5
    login_code_cooldown_seconds: int = 60
    login_code_daily_limit_per_email: int = 5
    global_daily_email_cap: int = 250
    brevo_timeout_seconds: int = 10
    cookie_secure: bool = True
    reminder_secret: str | None = field(default=None, repr=False)
    reminder_pending_stale_minutes: int = 15
    reminder_max_attempts: int = 3

    @property
    def student_email_pattern(self) -> re.Pattern[str]:
        return re.compile(self.student_email_regex)

    @property
    def session_ttl_seconds(self) -> int:
        return self.session_ttl_hours * 3600


def load_settings(
    env: Mapping[str, str] | None = None,
    *,
    load_dotenv_files: bool = True,
) -> Settings:
    if env is None:
        if load_dotenv_files:
            _load_env_files()
        source: Mapping[str, str] = os.environ
    else:
        source = env

    missing: list[str] = []

    def require_non_blank(name: str) -> str:
        val = source.get(name)
        if val is None or not val.strip():
            missing.append(name)
            return ""
        return val.strip()

    def require_present(name: str) -> str:
        val = source.get(name)
        if val is None:
            missing.append(name)
            return ""
        return val

    database_url = require_non_blank("DATABASE_URL")
    session_secret = require_non_blank("SESSION_SECRET")
    student_email_regex = require_non_blank("STUDENT_EMAIL_REGEX")
    spc_emails_raw = require_present("SPC_EMAILS")
    admin_emails_raw = require_present("ADMIN_EMAILS")

    if missing:
        names = ", ".join(missing)
        raise ConfigError(f"Missing required environment variables: {names}")

    try:
        re.compile(student_email_regex)
    except re.error as exc:
        raise ConfigError(
            "Invalid regex in environment variable STUDENT_EMAIL_REGEX"
        ) from exc

    brevo_api_key_raw = source.get("BREVO_API_KEY")
    brevo_api_key = brevo_api_key_raw.strip() if brevo_api_key_raw and brevo_api_key_raw.strip() else None

    brevo_sender_raw = source.get("BREVO_SENDER_EMAIL")
    brevo_sender_email = (
        normalize_email(brevo_sender_raw)
        if brevo_sender_raw and brevo_sender_raw.strip()
        else None
    )

    reminder_secret_raw = source.get("REMINDER_SECRET")
    reminder_secret = (
        reminder_secret_raw.strip()
        if reminder_secret_raw and reminder_secret_raw.strip()
        else None
    )

    cors_raw = source.get("CORS_ORIGINS", "http://localhost:5173")
    cors_origins = parse_origins(cors_raw) or ("http://localhost:5173",)

    return Settings(
        database_url=normalize_database_url(database_url),
        session_secret=session_secret,
        student_email_regex=student_email_regex,
        spc_emails=parse_email_list(spc_emails_raw),
        admin_emails=parse_email_list(admin_emails_raw),
        brevo_api_key=brevo_api_key,
        brevo_sender_email=brevo_sender_email,
        cors_origins=cors_origins,
        db_connect_timeout_seconds=_parse_positive_int(
            source, "DB_CONNECT_TIMEOUT_SECONDS", 10
        ),
        db_pool_timeout_seconds=_parse_positive_int(
            source, "DB_POOL_TIMEOUT_SECONDS", 10
        ),
        db_pool_recycle_seconds=_parse_positive_int(
            source, "DB_POOL_RECYCLE_SECONDS", 300
        ),
        session_ttl_hours=_parse_positive_int(source, "SESSION_TTL_HOURS", 168),
        login_code_ttl_minutes=_parse_positive_int(source, "LOGIN_CODE_TTL_MINUTES", 10),
        login_code_max_attempts=_parse_positive_int(source, "LOGIN_CODE_MAX_ATTEMPTS", 5),
        login_code_cooldown_seconds=_parse_positive_int(
            source, "LOGIN_CODE_COOLDOWN_SECONDS", 60
        ),
        login_code_daily_limit_per_email=_parse_positive_int(
            source, "LOGIN_CODE_DAILY_LIMIT_PER_EMAIL", 5
        ),
        global_daily_email_cap=_parse_positive_int(source, "GLOBAL_DAILY_EMAIL_CAP", 250),
        brevo_timeout_seconds=_parse_positive_int(source, "BREVO_TIMEOUT_SECONDS", 10),
        cookie_secure=_parse_bool(source, "COOKIE_SECURE", True),
        reminder_secret=reminder_secret,
        reminder_pending_stale_minutes=_parse_positive_int(
            source, "REMINDER_PENDING_STALE_MINUTES", 15
        ),
        reminder_max_attempts=_parse_positive_int(source, "REMINDER_MAX_ATTEMPTS", 3),
    )
