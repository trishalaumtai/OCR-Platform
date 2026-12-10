"""One reusable SQLite connection per worker thread, instead of a new connection for every call.

The stores used to open and close a connection for each query. Under load (the end-to-end
walkthroughs) that hung the whole backend: with SQLite 3.51.0 (the version bundled with the
development Python), threads opening and closing WAL connections at the same time ended up waiting
forever on SQLite's own internal file lock. Keeping a connection per thread avoids that churn and is
cheaper anyway.

Each connection is only ever used by the thread that opened it (``threading.local``), always inside
``use()``, which holds the connection's own lock. Connections are closed by ``close()`` (the app does
this at shutdown) or, at the latest, when the store is garbage collected. ``close()`` takes each
connection's lock first: a worker thread may still be finishing a query after the task that started it
was cancelled (``asyncio.to_thread`` cannot stop a thread), and closing a connection in use crashes
SQLite. ``check_same_thread=False`` is only there so that closing can happen from another thread.
"""

from __future__ import annotations

import sqlite3
import threading
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager

# How long close() waits for a connection still in use before leaving it to garbage collection.
CLOSE_WAIT_SECONDS = 10.0


def _close_all(connections: list[tuple[sqlite3.Connection, threading.Lock]], lock: threading.Lock) -> None:
    with lock:
        pending = list(connections)
        connections.clear()
    for connection, busy in pending:
        if not busy.acquire(timeout=CLOSE_WAIT_SECONDS):
            continue  # still in use: closed when it is garbage collected
        try:
            connection.close()
        except sqlite3.Error:
            pass
        finally:
            busy.release()


class ThreadConnections:
    def __init__(self, open_connection: Callable[[], sqlite3.Connection]) -> None:
        self._open = open_connection
        self._local = threading.local()
        self._lock = threading.Lock()
        self._connections: list[tuple[sqlite3.Connection, threading.Lock]] = []
        self._finalizer = weakref.finalize(self, _close_all, self._connections, self._lock)

    @contextmanager
    def use(self) -> Iterator[sqlite3.Connection]:
        """This thread's connection, never left inside a transaction, for the duration of the block."""
        entry = getattr(self._local, "entry", None)
        if entry is None:
            entry = (self._open(), threading.Lock())
            self._local.entry = entry
            with self._lock:
                self._connections.append(entry)
        connection, busy = entry
        with busy:
            if connection.in_transaction:  # a failed ROLLBACK earlier: never carry it over
                connection.rollback()
            try:
                yield connection
            finally:
                if connection.in_transaction:
                    connection.rollback()

    def close(self) -> None:
        self._local = threading.local()  # threads that come back later open a fresh connection
        self._finalizer()
        self._finalizer = weakref.finalize(self, _close_all, self._connections, self._lock)
