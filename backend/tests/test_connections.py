"""The per-thread SQLite connections the stores share (app/storage/connections.py)."""

import asyncio
import sqlite3
import threading

import pytest

from app.storage.accounts import AccountStore
from app.storage.connections import ThreadConnections


def opener(path):
    return lambda: sqlite3.connect(path, isolation_level=None, check_same_thread=False)


def get(connections):
    with connections.use() as connection:
        return connection


def test_one_connection_per_thread_reused(tmp_path):
    connections = ThreadConnections(opener(tmp_path / "db.sqlite"))
    first = get(connections)
    assert get(connections) is first
    other = []
    worker = threading.Thread(target=lambda: other.append(get(connections)))
    worker.start()
    worker.join()
    assert other[0] is not first
    connections.close()


def test_close_closes_every_connection_and_later_calls_reopen(tmp_path):
    connections = ThreadConnections(opener(tmp_path / "db.sqlite"))
    first = get(connections)
    connections.close()
    with pytest.raises(sqlite3.ProgrammingError):
        first.execute("SELECT 1")
    with connections.use() as connection:
        assert connection.execute("SELECT 1").fetchone() == (1,)
    connections.close()


def test_a_connection_is_never_left_inside_a_transaction(tmp_path):
    connections = ThreadConnections(opener(tmp_path / "db.sqlite"))
    with connections.use() as connection:
        connection.execute("BEGIN IMMEDIATE")
    with connections.use() as connection:
        assert not connection.in_transaction
    connections.close()


def test_close_waits_for_a_connection_still_in_use(tmp_path):
    """A worker thread can still be running a query after its task was cancelled at shutdown:
    closing its connection under it crashed SQLite (segfault)."""
    connections = ThreadConnections(opener(tmp_path / "db.sqlite"))
    started, finish, results = threading.Event(), threading.Event(), []

    def worker():
        with connections.use() as connection:
            started.set()
            finish.wait(5)
            results.append(connection.execute("SELECT 1").fetchone())

    thread = threading.Thread(target=worker)
    thread.start()
    started.wait(5)
    closer = threading.Thread(target=connections.close)
    closer.start()
    closer.join(0.2)
    assert closer.is_alive()  # waiting for the worker, not closing under it
    finish.set()
    thread.join(5)
    closer.join(5)
    assert results == [(1,)] and not closer.is_alive()


def test_many_threads_writing_at_once_do_not_hang(tmp_path):
    """The e2e backend hung when every call opened and closed its own WAL connection."""
    accounts = AccountStore(tmp_path / "platform.db")
    accounts.prepare()

    async def many():
        return await asyncio.gather(*(accounts.hit(f"key-{i % 4}", 10_000, 60) for i in range(2_000)))

    assert asyncio.run(asyncio.wait_for(many(), timeout=60)) == [None] * 2_000
    accounts.close()
