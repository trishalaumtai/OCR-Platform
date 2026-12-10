"""scripts/migrate_sqlite.py: the one-off copy of the old SQLite database into PostgreSQL."""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from app.storage.accounts import AccountStore
from app.storage.connections import Database
from app.storage.documents import DocumentStore, format_time
from scripts.migrate_sqlite import copy, read_sqlite

from .conftest import make_settings

OLD_SCHEMA = """
CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE rate_events (key TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE page_charges (job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, day TEXT NOT NULL, pages INTEGER NOT NULL,
    idem_key TEXT, created_at TEXT NOT NULL);
CREATE TABLE job_slots (job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, service_job_id TEXT, created_at TEXT NOT NULL,
    released_at TEXT);
CREATE TABLE documents (id TEXT PRIMARY KEY, body TEXT NOT NULL CHECK (json_valid(body)));
CREATE TABLE batches (id TEXT PRIMARY KEY, body TEXT NOT NULL CHECK (json_valid(body)));
"""

RESULT = {"page_count": 1, "pages": [{"page_number": 0, "elements": [
    {"type": "Table", "text": "\\begin{tabular}{ll}a & b\\end{tabular}", "bbox": {"xmin": 0.1, "ymin": 0.2, "xmax": 0.9, "ymax": 0.5}},
]}], "warnings": []}


def old_database(path, now):
    future, past = format_time(now + timedelta(hours=5)), format_time(now - timedelta(hours=1))
    with sqlite3.connect(path) as db:
        db.executescript(OLD_SCHEMA)
        db.execute("INSERT INTO users VALUES ('u1', 'Alice', '$argon2id$hash', 1, ?)", (format_time(now),))
        db.execute("INSERT INTO users VALUES ('u2', 'bob', '$argon2id$other', 0, ?)", (format_time(now),))
        db.execute("INSERT INTO sessions VALUES ('live', 'u1', ?, ?)", (format_time(now), future))
        db.execute("INSERT INTO sessions VALUES ('old', 'u1', ?, ?)", (format_time(now), past))
        db.execute("INSERT INTO page_charges VALUES ('job-1', 'u1', ?, 3, 'key-12345', ?)",
                   (now.date().isoformat(), format_time(now)))
        db.execute("INSERT INTO page_charges VALUES ('ancient', 'u1', '2000-01-01', 3, NULL, ?)", (format_time(now),))
        db.execute("INSERT INTO job_slots VALUES ('job-1', 'u1', NULL, ?, NULL)", (format_time(now),))
        db.execute("INSERT INTO documents VALUES ('job-1', ?)", (json.dumps(
            {"id": "job-1", "owner": "user:u1", "user_id": "u1", "status": "done", "created_at": format_time(now),
             "expires_at": future, "result": RESULT, "corrections": {"0:0": "fixed"}}),))
        db.execute("INSERT INTO documents VALUES ('expired', ?)", (json.dumps(
            {"id": "expired", "owner": "user:u1", "status": "done", "expires_at": past}),))
        db.execute("INSERT INTO batches VALUES ('b1', ?)", (json.dumps(
            {"id": "b1", "owner": "user:u1", "goal": "tables", "created_at": format_time(now), "expires_at": future}),))


def test_accounts_live_sessions_and_documents_are_copied_once(tmp_path):
    now = datetime.now(timezone.utc)
    old_database(tmp_path / "platform.db", now)
    settings = make_settings()
    database = Database(settings.database_url, schema=settings.database_schema)
    store = DocumentStore(database, retention_seconds=24 * 3600)
    store.prepare()
    accounts = AccountStore(database)
    accounts.prepare()

    rows = read_sqlite(tmp_path / "platform.db", now)
    assert {k: len(v) for k, v in rows.items()} == {
        "users": 2, "sessions": 1, "page_charges": 1, "job_slots": 1, "documents": 1, "batches": 1,
    }
    assert copy(rows, database) == {
        "users": 2, "sessions": 1, "page_charges": 1, "job_slots": 1, "documents": 1, "batches": 1,
    }
    # Same accounts and password hashes (case-insensitive usernames still work), disabled stays disabled.
    alice = accounts.find_user("alice")
    assert alice["id"] == "u1" and alice["password_hash"] == "$argon2id$hash" and alice["active"] is True
    assert accounts.find_user("BOB")["active"] is False
    # The nested OCR result and corrections arrive unchanged.
    import asyncio

    job = asyncio.run(store.get_job("job-1", owner="user:u1"))
    assert job["result"] == RESULT and job["corrections"] == {"0:0": "fixed"}
    assert asyncio.run(store.get_batch("b1", owner="user:u1"))["goal"] == "tables"
    assert asyncio.run(accounts.usage("u1"))[0] == 3  # today's pages still count

    # Running it again copies nothing twice.
    assert copy(read_sqlite(tmp_path / "platform.db", now), database) == {
        "users": 0, "sessions": 0, "page_charges": 0, "job_slots": 0, "documents": 0, "batches": 0,
    }
    database.close()
