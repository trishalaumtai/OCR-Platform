"""The PostgreSQL connection pool the stores share (app/storage/connections.py)."""

import asyncio
import threading
import time

import pytest

from app.storage.accounts import AccountStore
from app.storage.connections import Database, DatabaseNotConfigured

from .conftest import TEST_DATABASE_URL, make_settings


@pytest.fixture
def database():
    settings = make_settings()
    db = Database(settings.database_url, schema=settings.database_schema, pool_size=4)
    db.prepare("CREATE TABLE IF NOT EXISTS counter (n INTEGER NOT NULL)")
    db.execute("INSERT INTO counter (n) VALUES (0)")
    yield db
    db.close()


def test_a_url_is_required_and_the_schema_name_is_checked():
    with pytest.raises(DatabaseNotConfigured, match="DATABASE_URL"):
        Database("")
    with pytest.raises(ValueError):
        Database(TEST_DATABASE_URL, schema="public; DROP TABLE users")


def test_each_schema_sees_only_its_own_tables(database):
    other = Database(TEST_DATABASE_URL, schema=make_settings().database_schema)
    other.prepare("CREATE TABLE IF NOT EXISTS counter (n INTEGER NOT NULL)")
    assert other.execute("SELECT COUNT(*) AS n FROM counter")[0]["n"] == 0
    assert database.execute("SELECT COUNT(*) AS n FROM counter")[0]["n"] == 1
    other.close()


def test_a_failed_transaction_is_rolled_back(database):
    with pytest.raises(RuntimeError):
        with database.transaction() as cursor:
            cursor.execute("UPDATE counter SET n = 99")
            raise RuntimeError("boom")
    assert database.execute("SELECT n FROM counter")[0]["n"] == 0


def test_the_advisory_lock_makes_check_then_write_atomic(database):
    """Without the lock, two read-then-increment transactions at once would both read the same n."""

    def increment():
        def work(cursor):
            cursor.execute("SELECT n FROM counter")
            n = cursor.fetchone()["n"]
            time.sleep(0.01)  # widen the race window
            cursor.execute("UPDATE counter SET n = %s", (n + 1,))

        database.run(work, lock="counter")

    threads = [threading.Thread(target=increment) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert database.execute("SELECT n FROM counter")[0]["n"] == 20


def test_close_waits_for_a_query_still_running_and_later_calls_reopen(database):
    """A worker thread can still be running a query after its task was cancelled at shutdown."""
    results = []
    worker = threading.Thread(target=lambda: results.append(database.execute("SELECT pg_sleep(0.3), 1 AS one")))
    worker.start()
    time.sleep(0.1)
    database.close()
    worker.join(5)
    assert results and results[0][0]["one"] == 1
    assert database.closed
    assert database.execute("SELECT n FROM counter")[0]["n"] == 0  # reopened
    assert not database.closed


def test_a_dropped_connection_is_replaced(database):
    """After PostgreSQL drops a connection (restart, network), the pool hands out a working one."""
    database.close()
    database._pool_size = 1  # one connection, so the next call must get the dropped one back
    (row,) = database.execute("SELECT pg_backend_pid() AS pid")
    killer = Database(TEST_DATABASE_URL, schema=database.schema)
    killer.execute("SELECT pg_terminate_backend(%s)", (row["pid"],))
    killer.close()
    assert database.execute("SELECT n FROM counter")[0]["n"] == 0


def test_many_threads_writing_at_once_do_not_hang():
    """The e2e backend once hung under parallel writes (with SQLite); keep the load test."""
    settings = make_settings()
    database = Database(settings.database_url, schema=settings.database_schema, pool_size=4)
    accounts = AccountStore(database)
    accounts.prepare()

    async def many():
        return await asyncio.gather(*(accounts.hit(f"key-{i % 4}", 10_000, 60) for i in range(2_000)))

    assert asyncio.run(asyncio.wait_for(many(), timeout=60)) == [None] * 2_000
    assert database.execute("SELECT COUNT(*) AS n FROM rate_events")[0]["n"] == 2_000
    database.close()
