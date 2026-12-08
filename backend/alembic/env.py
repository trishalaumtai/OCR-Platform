"""Alembic environment: one URL (DATABASE_URL if set, else the SQLite default), sync drivers."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import Settings
from app.db.models import Base

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    """The URL to migrate: what run_migrations injected, else DATABASE_URL, else the default."""
    injected = config.attributes.get("sqlalchemy_url")
    if injected:
        return _sync(injected)
    explicit = os.environ.get("DATABASE_URL", "").strip()
    if explicit:
        # strip the async driver (aiosqlite/asyncpg): Alembic runs on sync drivers
        return _sync(explicit)
    return _sync(Settings().resolved_database_url)


def _sync(url: str) -> str:
    scheme, _, rest = url.partition("://")
    return scheme.split("+")[0] + ("://" + rest if rest else "")


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
