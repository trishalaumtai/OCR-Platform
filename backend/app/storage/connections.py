"""One reusable SQLite connection per worker thread, instead of a new connection for every call.

The stores used to open and close a connection for each query. Under load (the end-to-end
walkthroughs) that hung the whole backend: with SQLite 3.51.0 (the version bundled with the
development Python), threads opening and closing WAL connections at the same time ended up waiting
forever on SQLite's own internal file lock. Keeping a connection per thread avoids that churn and is
cheaper anyway.

Each connection is only ever used by the thread that opened it (``threading.local``). Connections are
closed by ``close()`` (the app does this at shutdown) or, at the latest, when the store is garbage
collected. ``check_same_thread=False`` is only there so that closing can happen from another thread.
"""

from __future__ import annotations

import sqlite3
import threading
import weakref
from collections.abc import Callable


def _close_all(connections: list[sqlite3.Connection], lock: threading.Lock) -> None:
    with lock:
        while connections:
            try:
                connections.pop().close()
            except sqlite3.Error:
                pass


class ThreadConnections:
    def __init__(self, open_connection: Callable[[], sqlite3.Connection]) -> None:
        self._open = open_connection
        self._local = threading.local()
        self._lock = threading.Lock()
        self._connections: list[sqlite3.Connection] = []
        self._finalizer = weakref.finalize(self, _close_all, self._connections, self._lock)

    def get(self) -> sqlite3.Connection:
        """This thread's connection, never left inside a transaction."""
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = self._open()
            self._local.connection = connection
            with self._lock:
                self._connections.append(connection)
        elif connection.in_transaction:  # a failed ROLLBACK earlier: never carry it over
            connection.rollback()
        return connection

    def close(self) -> None:
        self._local = threading.local()  # threads that come back later open a fresh connection
        self._finalizer()
        self._finalizer = weakref.finalize(self, _close_all, self._connections, self._lock)
