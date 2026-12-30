from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import make_url

from app.config import ConfigError, _load_env_files, normalize_database_url
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_database_url() -> str:
    configured = config.get_main_option("sqlalchemy.url")
    if configured and configured.strip():
        return normalize_database_url(configured)

    _load_env_files()
    env_url = os.environ.get("DATABASE_URL")
    if not env_url or not env_url.strip():
        raise ConfigError("Missing required environment variable: DATABASE_URL")
    return normalize_database_url(env_url)


def run_migrations_offline() -> None:
    url = _get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _get_database_url()
    parsed = make_url(url)

    connect_args: dict[str, int] = {}
    if parsed.get_backend_name() == "postgresql":
        timeout_raw = os.environ.get("DB_CONNECT_TIMEOUT_SECONDS", "10").strip()
        try:
            timeout_val = int(timeout_raw) if timeout_raw else 10
        except ValueError as exc:
            raise ConfigError(
                "Environment variable DB_CONNECT_TIMEOUT_SECONDS must be a positive integer"
            ) from exc
        if timeout_val <= 0:
            raise ConfigError(
                "Environment variable DB_CONNECT_TIMEOUT_SECONDS must be a positive integer"
            )
        connect_args["connect_timeout"] = timeout_val

    connectable = create_engine(
        url,
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
