"""Engine and session factory for the platform database, plus the migration runner.

All SQLite-specific setup lives here (the one place dialect details are allowed):
WAL journal, a busy timeout so concurrent writers wait instead of failing, foreign
keys on, and write transactions started as BEGIN IMMEDIATE so a writer never gets
detection-failed halfway through. Swap in PostgreSQL later by changing DATABASE_URL:
everything else in the app is dialect-neutral.
"""

from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from ..config import Settings

log = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
ALEMBIC_DIRECTORY = BACKEND_DIR / "alembic"


class Database:
    """Owns the async engine and the session factory; created once per app."""

    def __init__(self, settings: Settings) -> None:
        self.url = settings.resolved_database_url
        self.is_sqlite = self.url.startswith("sqlite")
        self._engine = create_async_engine(
            self.url,
            connect_args=self._connect_args(),
        )
        self.session_factory = async_sessionmaker(self._engine, expire_on_commit=False)
        self._attach_dialect_events()

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    def _connect_args(self) -> dict:
        # aiosqlite passes these to sqlite3.connect; timeout = busy timeout in seconds.
        if self.is_sqlite:
            return {"timeout": 5.0}
        return {}

    def _attach_dialect_events(self) -> None:
        if not self.is_sqlite:
            return
        engine = self._engine

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_on_connect(dbapi_connection, connection_record):  # noqa: ANN001
            # SQLAlchemy emits BEGIN/COMMIT/ROLLBACK itself (next listener); the driver
            # must not do it implicitly. journal_mode=WAL sticks to the database file,
            # the other pragmas are per connection and so set on every one.
            dbapi_connection.isolation_level = None
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

        @event.listens_for(engine.sync_engine, "begin")
        def _sqlite_begin(connection):  # noqa: ANN001
            # Writers announce themselves at the start, so a busy SQLite waits (busy_timeout)
            # instead of failing with "database is locked" halfway through the transaction.
            connection.exec_driver_sql("BEGIN IMMEDIATE")

    async def dispose(self) -> None:
        await self._engine.dispose()

    async def checkpoint(self) -> str:
        """Periodically fold the WAL back into the main file (keeps backups and size sane)."""
        if not self.is_sqlite:
            return "skipped"
        try:
            async with self._engine.connect() as connection:
                row = (await connection.exec_driver_sql("PRAGMA wal_checkpoint(RESTART)")).fetchone()
            return f"ok({row[0]})" if row else "ok"
        except Exception as error:  # a checkpoint is best effort; busy DBs simply try again
            log.info("wal checkpoint skipped (%s)", type(error).__name__)
            return "busy"


def _sync_url(url: str) -> str:
    """Alembic runs on a plain sync driver: strip the async driver suffix."""
    scheme, _, rest = url.partition("://")
    return scheme.split("+")[0] + ("://" + rest if rest else "")


def run_migrations(url: str) -> None:
    """Bring the database up to the latest revision (alembic upgrade head).

    Called once per process per database URL (memoised) from create_app, and also
    usable from the CLI: `cd backend && alembic upgrade head`.
    """
    if _already_migrated(url):
        return
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(ALEMBIC_DIRECTORY))
    config.attributes["sqlalchemy_url"] = url
    command.upgrade(config, "head")
    _mark_migrated(url)


def _already_migrated(url: str) -> bool:
    if not hasattr(_already_migrated, "urls"):
        _already_migrated.urls: set[str] = set()
    return url in _already_migrated.urls


def _mark_migrated(url: str) -> None:
    _already_migrated.urls.add(url)
