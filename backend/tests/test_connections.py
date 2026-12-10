"""The per-thread SQLite connections the stores share (app/storage/connections.py)."""

import asyncio
import sqlite3
import threading

import pytest

from app.storage.accounts import AccountStore
from app.storage.connections import ThreadConnections


def opener(path):
    return lambda: sqlite3.connect(path, isolation_level=None, check_same_thread=False)


def test_one_connection_per_thread_reused(tmp_path):
    connections = ThreadConnections(opener(tmp_path / "db.sqlite"))
    first = connections.get()
    assert connections.get() is first
    other = []
    worker = threading.Thread(target=lambda: other.append(connections.get()))
    worker.start()
    worker.join()
    assert other[0] is not first
    connections.close()


def test_close_closes_every_connection_and_later_calls_reopen(tmp_path):
    connections = ThreadConnections(opener(tmp_path / "db.sqlite"))
    first = connections.get()
    connections.close()
    with pytest.raises(sqlite3.ProgrammingError):
        first.execute("SELECT 1")
    assert connections.get().execute("SELECT 1").fetchone() == (1,)
    connections.close()


def test_a_connection_is_never_handed_out_inside_a_transaction(tmp_path):
    connections = ThreadConnections(opener(tmp_path / "db.sqlite"))
    connections.get().execute("BEGIN IMMEDIATE")
    assert not connections.get().in_transaction
    connections.close()


def test_many_threads_writing_at_once_do_not_hang(tmp_path):
    """The e2e backend hung when every call opened and closed its own WAL connection."""
    accounts = AccountStore(tmp_path / "platform.db")
    accounts.prepare()

    async def many():
        return await asyncio.gather(*(accounts.hit(f"key-{i % 4}", 10_000, 60) for i in range(2_000)))

    assert asyncio.run(asyncio.wait_for(many(), timeout=60)) == [None] * 2_000
    accounts.close()
