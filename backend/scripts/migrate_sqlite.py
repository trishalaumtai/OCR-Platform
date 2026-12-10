"""Copy the data of the old SQLite database (DATA_DIR/platform.db) into PostgreSQL, once.

    .venv/bin/python -m scripts.migrate_sqlite --dry-run      # count what would be copied
    .venv/bin/python -m scripts.migrate_sqlite                 # copy it
    .venv/bin/python -m scripts.migrate_sqlite --sqlite path/to/platform.db

The target is the database in backend/.env (DATABASE_URL, DATABASE_SCHEMA). Stop the backend first.

What is copied: accounts (with their password hashes, so nobody needs a new password), sessions that
have not expired (people stay signed in), today's and yesterday's page charges (the daily quota stays
right), job slots still held, and documents and batches that have not expired (with their nested
OCR results, unchanged). Rate-limit events are not copied (they only matter for a minute).
Uploaded files stay where they are on disk; the documents keep pointing to them.

Rows that already exist in PostgreSQL are left alone, so running it twice copies nothing twice. The
SQLite file is opened read-only and never changed: delete it yourself once you are happy.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from psycopg.types.json import Jsonb

from app.config import Settings
from app.storage.accounts import AccountStore
from app.storage.connections import Database
from app.storage.documents import DocumentStore, format_time, json_safe


def _time(text: str | None) -> datetime | None:
    if not text:
        return None
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _tables(source: sqlite3.Connection) -> set[str]:
    return {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def read_sqlite(path: Path, now: datetime) -> dict[str, list]:
    """Everything worth copying, already converted to PostgreSQL's types."""
    source = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    tables = _tables(source)
    stamp = format_time(now)
    rows: dict[str, list] = {name: [] for name in ("users", "sessions", "page_charges", "job_slots", "documents", "batches")}
    if "users" in tables:
        rows["users"] = [
            (r["id"], r["username"], r["password_hash"], bool(r["active"]), _time(r["created_at"]))
            for r in source.execute("SELECT * FROM users")
        ]
    if "sessions" in tables:
        rows["sessions"] = [
            (r["token_hash"], r["user_id"], _time(r["created_at"]), _time(r["expires_at"]))
            for r in source.execute("SELECT * FROM sessions WHERE expires_at > ?", (stamp,))
        ]
    if "page_charges" in tables:
        since = (now - timedelta(days=1)).date().isoformat()
        rows["page_charges"] = [
            (r["job_id"], r["user_id"], date.fromisoformat(r["day"]), r["pages"], r["idem_key"], _time(r["created_at"]))
            for r in source.execute("SELECT * FROM page_charges WHERE day >= ?", (since,))
        ]
    if "job_slots" in tables:
        rows["job_slots"] = [
            (r["job_id"], r["user_id"], r["service_job_id"], _time(r["created_at"]), None)
            for r in source.execute("SELECT * FROM job_slots WHERE released_at IS NULL")
        ]
    for table in ("documents", "batches"):
        if table in tables:
            rows[table] = [
                (r["id"], json.loads(r["body"]))
                for r in source.execute(f"SELECT id, body FROM {table} WHERE json_extract(body, '$.expires_at') > ?", (stamp,))
            ]
    source.close()
    return rows


INSERTS = {
    "users": "INSERT INTO users (id, username, password_hash, active, created_at) VALUES (%s, %s, %s, %s, %s)",
    "sessions": "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (%s, %s, %s, %s)",
    "page_charges": "INSERT INTO page_charges (job_id, user_id, day, pages, idem_key, created_at) VALUES (%s, %s, %s, %s, %s, %s)",
    "job_slots": "INSERT INTO job_slots (job_id, user_id, service_job_id, created_at, released_at) VALUES (%s, %s, %s, %s, %s)",
    "documents": "INSERT INTO documents (id, body) VALUES (%s, %s)",
    "batches": "INSERT INTO batches (id, body) VALUES (%s, %s)",
}


def copy(rows: dict[str, list], database: Database) -> dict[str, int]:
    """Insert every row in one transaction; existing rows (same key or username) are skipped."""
    copied: dict[str, int] = {}

    def work(cursor) -> None:
        for table in ("users", "sessions", "page_charges", "job_slots", "documents", "batches"):
            copied[table] = 0
            for row in rows[table]:
                if table in ("documents", "batches"):
                    row = (row[0], Jsonb(json_safe(row[1])))
                cursor.execute(INSERTS[table] + " ON CONFLICT DO NOTHING", row)
                copied[table] += cursor.rowcount

    database.run(work)
    return copied


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m scripts.migrate_sqlite", description=__doc__.split("\n\n")[0])
    parser.add_argument("--sqlite", help="the SQLite file (default: DATA_DIR/platform.db)")
    parser.add_argument("--dry-run", action="store_true", help="only count what would be copied")
    args = parser.parse_args(argv)
    settings = Settings()
    path = Path(args.sqlite) if args.sqlite else settings.data_dir / "platform.db"
    if not path.is_file():
        sys.exit("No SQLite database found there (nothing to migrate).")
    rows = read_sqlite(path, datetime.now(timezone.utc))
    print("Found:", ", ".join(f"{len(v)} {k}" for k, v in rows.items()))
    if args.dry_run:
        return
    database = Database(settings.database_url, schema=settings.database_schema)
    DocumentStore(database, retention_seconds=settings.retention_hours * 3600).prepare()
    AccountStore(database).prepare()
    copied = copy(rows, database)
    database.close()
    print("Copied:", ", ".join(f"{n} {k}" for k, n in copied.items()), "(rows already there were skipped)")


if __name__ == "__main__":
    main()
