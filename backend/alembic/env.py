"""Alembic environment.

The URL comes from app settings (DATABASE_URL). Tests pass an explicit URL through
``config.attributes["database_url"]`` to migrate a throwaway database.
"""

import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.log_privacy import carries_data, format_private
from app.core.settings import get_settings
from app.db.base import Base

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    url = config.attributes.get("database_url")
    return str(url) if url else get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_database_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    try:
        run_migrations_online()
    except Exception as error:
        # A failed update would print the driver's detail, which can quote a client's row
        # ("Key (email)=(...) is duplicated"), into the release log. Same rule as the app.
        if not carries_data(error):
            raise
        sys.stderr.write(f"Database update failed\n{format_private(error)}\n")
        raise SystemExit(1) from None
