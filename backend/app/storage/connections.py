"""The PostgreSQL connection pool shared by the document store and the account store.

One ``Database`` per app: a ``psycopg_pool.ConnectionPool`` (psycopg 3, synchronous). The stores run
their queries in worker threads (``asyncio.to_thread``), exactly as they did with SQLite, so nothing
is tied to an event loop and the tests, scripts and background tasks can all use the same stores.

- ``schema``: every connection sets ``search_path`` to it. Production uses ``public``; each test uses
  its own throwaway schema, so tests never see each other's rows.
- Broken connections (PostgreSQL restarted, network drop) are checked and replaced by the pool.
- ``transaction(lock=...)``: the work runs in one transaction. ``lock`` names an advisory lock taken
  first (``pg_advisory_xact_lock``) and released at commit or rollback. This is how the limits stay
  atomic: SQLite serialised every write with ``BEGIN IMMEDIATE``; here only writes that check and
  then change the same thing (one user's quota and queue, one rate-limit key, the dispatcher's
  global cap) wait for each other.
"""

from __future__ import annotations

import atexit
import re
import threading
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA_PATTERN = re.compile(r"[a-z_][a-z0-9_]{0,62}")
CLOSE_WAIT_SECONDS = 10.0

# Every Database still open, so the tests can close what a test left open (see tests/conftest.py).
_open_databases: "weakref.WeakSet[Database]" = weakref.WeakSet()
_registry_lock = threading.Lock()


class DatabaseNotConfigured(RuntimeError):
    pass


class Database:
    def __init__(self, url: str, *, schema: str = "public", pool_size: int = 10) -> None:
        if not url:
            raise DatabaseNotConfigured(
                "DATABASE_URL is not set. Put e.g. postgresql://USER:PASSWORD@localhost:5432/ocr_platform "
                "in backend/.env (see docs/DATABASE.md)."
            )
        if not SCHEMA_PATTERN.fullmatch(schema):
            raise ValueError("DATABASE_SCHEMA must be lower-case letters, digits and _")
        self.schema = schema
        self._url = url
        self._pool_size = pool_size
        self._pool: ConnectionPool | None = None
        self._pool_lock = threading.Lock()
        self._open_pool()

    def _open_pool(self) -> ConnectionPool:
        """The pool, opened now if it is not open (also again after ``close()``: the app closes it
        at shutdown, and a test may start the same app again)."""
        with self._pool_lock:
            if self._pool is None:
                pool = ConnectionPool(
                    self._url,
                    min_size=1,
                    max_size=self._pool_size,
                    configure=self._configure,
                    check=ConnectionPool.check_connection,
                    name="ocr-platform",
                    open=False,
                )
                pool.open(wait=True, timeout=10)
                self._pool = pool
                with _registry_lock:
                    _open_databases.add(self)
            return self._pool

    def _configure(self, connection: psycopg.Connection) -> None:
        connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        connection.commit()

    # ── use ───────────────────────────────────────────────────────────────────

    @contextmanager
    def transaction(self, *, lock: str | None = None) -> Iterator[psycopg.Cursor]:
        """A cursor (rows as dicts) inside one transaction: committed if the block ends normally,
        rolled back if it raises. ``lock``: an advisory lock key held until the end."""
        with self._open_pool().connection() as connection, connection.transaction():
            with connection.cursor(row_factory=dict_row) as cursor:
                if lock is not None:
                    cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock,))
                yield cursor

    def execute(self, query: str, params: tuple | dict = ()) -> list[dict]:
        """Run one statement in its own transaction; the rows it returns (if any), as dicts."""
        with self.transaction() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall() if cursor.description else []

    def run(self, work: Callable[[psycopg.Cursor], Any], *, lock: str | None = None) -> Any:
        with self.transaction(lock=lock) as cursor:
            return work(cursor)

    def connect_unpooled(self, **kwargs: Any) -> psycopg.Connection:
        """A separate connection outside the pool (the process lock holds one for the app's lifetime)."""
        connection = psycopg.connect(self._url, **kwargs)
        self._configure(connection)
        return connection

    # ── set-up and shutdown ───────────────────────────────────────────────────

    def prepare(self, schema_sql: str) -> None:
        """Create the schema (if not public) and run ``schema_sql`` (idempotent DDL), serialised
        between processes so two stores starting at once never race on CREATE."""
        with self._open_pool().connection() as connection, connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended('ocr-platform:schema', 0))")
            if self.schema != "public":
                connection.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(self.schema)))
            connection.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(self.schema)))
            connection.execute(schema_sql)

    def vacuum(self, *tables: str) -> None:
        """VACUUM the tables (cannot run inside a transaction, so on an autocommit connection)."""
        with self._open_pool().connection() as connection:
            connection.autocommit = True
            try:
                connection.execute(
                    sql.SQL("VACUUM {}").format(sql.SQL(", ").join(sql.Identifier(t) for t in tables))
                )
            finally:
                connection.autocommit = False

    @property
    def closed(self) -> bool:
        return self._pool is None

    def close(self) -> None:
        """Close the pool, waiting for connections still in use (a cancelled request's worker
        thread may still be finishing a query). Using the database again reopens it."""
        with self._pool_lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.close(timeout=CLOSE_WAIT_SECONDS)
        with _registry_lock:
            _open_databases.discard(self)


def close_all_databases() -> None:
    """Close every Database still open (tests call this after each test)."""
    with _registry_lock:
        pending = list(_open_databases)
    for database in pending:
        database.close()


# Scripts (scripts/users.py, ...) end without closing their pool: close it so the exit is immediate.
atexit.register(close_all_databases)
