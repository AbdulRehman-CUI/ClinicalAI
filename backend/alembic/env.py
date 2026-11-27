"""Alembic migration environment."""

from __future__ import annotations

from logging.config import fileConfig
from pathlib import Path
import sys

from alembic import context
from sqlalchemy import create_engine, event, pool

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.migration_config import migration_url  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db import models  # noqa: E402,F401

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

database_url = migration_url(config, context.get_x_argument(as_dictionary=True))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations without creating an engine."""
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations with a live database connection."""
    if database_url.get_backend_name() == "sqlite" and database_url.database != ":memory:":
        Path(database_url.database).parent.mkdir(parents=True, exist_ok=True)
    connectable = create_engine(database_url, poolclass=pool.NullPool, hide_parameters=True)

    if database_url.get_backend_name() == "sqlite":
        # sqlite3's legacy transaction mode otherwise commits DDL outside BEGIN.
        @event.listens_for(connectable, "connect")
        def sqlite_connect(dbapi_connection, _):
            dbapi_connection.isolation_level = None

        @event.listens_for(connectable, "begin")
        def sqlite_begin(connection):
            connection.exec_driver_sql("BEGIN")

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          transactional_ddl=True)

        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
