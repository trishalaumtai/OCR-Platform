"""Accounts and usage accounting: users, sign-in sessions, rate-limit events, daily page charges and
active-job slots (see docs/ACCESS_CONTROL.md).

These are operational records, so they are ordinary relational tables in the same SQLite file as the
document store. OCR results themselves stay nested JSON documents (storage/documents.py).

Every check-and-write that enforces a limit runs inside one ``BEGIN IMMEDIATE`` transaction, so two
requests can never both take the last page of a quota or the last job slot. Like the document store,
this uses plain ``sqlite3`` with one reused connection per worker thread, run through
``asyncio.to_thread``.

Page charges are deliberately separate from documents: deleting a document, or its 24-hour expiry,
never gives pages back.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .connections import ThreadConnections
from .documents import format_time, utcnow

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,           -- sha256 of the cookie value; the token itself is never stored
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_by_user ON sessions (user_id);
CREATE TABLE IF NOT EXISTS rate_events (
    key  TEXT NOT NULL,                     -- e.g. 'ocr-ip:203.0.113.9', 'ocr-user:<id>', 'login-ip:...'
    at   REAL NOT NULL                      -- seconds since the epoch
);
CREATE INDEX IF NOT EXISTS rate_events_by_key ON rate_events (key, at);
CREATE TABLE IF NOT EXISTS page_charges (
    job_id     TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    day        TEXT NOT NULL,               -- UTC date, 'YYYY-MM-DD'
    pages      INTEGER NOT NULL CHECK (pages > 0),
    idem_key   TEXT,                        -- the client's Idempotency-Key, if it sent one
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS page_charges_by_user_day ON page_charges (user_id, day);
CREATE INDEX IF NOT EXISTS page_charges_by_idem ON page_charges (user_id, idem_key);
CREATE TABLE IF NOT EXISTS job_slots (
    job_id          TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    service_job_id  TEXT,                   -- set when the OCR service queued the job (long documents)
    created_at      TEXT NOT NULL,
    released_at     TEXT                    -- NULL while the job may still be running upstream
);
CREATE INDEX IF NOT EXISTS job_slots_active ON job_slots (user_id) WHERE released_at IS NULL;
"""


def utc_day(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d")


def next_utc_midnight(moment: datetime) -> datetime:
    return (moment + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Limits:
    daily_pages: int
    max_active_jobs: int
    max_active_global: int | None


@dataclass(frozen=True)
class Reservation:
    """The outcome of ``reserve``. ``status`` is one of: reserved, existing, quota, active, busy."""

    status: str
    job_id: str | None = None
    pages_used: int = 0
    active_jobs: int = 0


class AccountStore:
    def __init__(self, path: Path | str, *, clock: Callable[[], datetime] = utcnow) -> None:
        self.path = Path(path)
        self._clock = clock
        self._connections = ThreadConnections(self._open_connection)

    def prepare(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connect().executescript(_SCHEMA)

    def close(self) -> None:
        """Close every connection the store has opened (at shutdown)."""
        self._connections.close()

    def now(self) -> datetime:
        return self._clock()

    # ── plumbing ──────────────────────────────────────────────────────────────

    def _open_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0, isolation_level=None, check_same_thread=False)
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.row_factory = sqlite3.Row
        return connection

    def _connect(self) -> sqlite3.Connection:
        """This thread's connection (storage/connections.py), never inside a transaction."""
        return self._connections.get()

    def _transaction(self, work: Callable[[sqlite3.Connection], Any]) -> Any:
        connection = self._connect()
        connection.execute("BEGIN IMMEDIATE")  # take the write lock before reading
        try:
            result = work(connection)
            connection.execute("COMMIT")
            return result
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise

    def _read(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        return self._connect().execute(sql, params).fetchall()

    async def _run(self, function: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(function, *args)

    # ── users (provisioned by an administrator: scripts/users.py) ─────────────

    def create_user(self, username: str, password_hash: str) -> str:
        user_id = uuid.uuid4().hex
        self._transaction(
            lambda c: c.execute(
                "INSERT INTO users (id, username, password_hash, active, created_at) VALUES (?, ?, ?, 1, ?)",
                (user_id, username, password_hash, format_time(self._clock())),
            )
        )
        return user_id

    def find_user(self, username: str) -> dict | None:
        rows = self._read("SELECT * FROM users WHERE username = ?", (username,))
        return dict(rows[0]) if rows else None

    def list_users(self) -> list[dict]:
        return [dict(r) for r in self._read("SELECT id, username, active, created_at FROM users ORDER BY username")]

    def set_active(self, username: str, active: bool) -> bool:
        def work(c: sqlite3.Connection) -> bool:
            changed = c.execute("UPDATE users SET active = ? WHERE username = ?", (int(active), username)).rowcount
            if changed and not active:  # disabling signs the user out everywhere
                c.execute("DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = ?)", (username,))
            return changed > 0

        return self._transaction(work)

    def set_password(self, username: str, password_hash: str) -> bool:
        def work(c: sqlite3.Connection) -> bool:
            changed = c.execute("UPDATE users SET password_hash = ? WHERE username = ?", (password_hash, username)).rowcount
            if changed:  # a new password ends every existing session
                c.execute("DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = ?)", (username,))
            return changed > 0

        return self._transaction(work)

    async def find_user_async(self, username: str) -> dict | None:
        return await self._run(self.find_user, username)

    async def update_password_hash(self, user_id: str, password_hash: str) -> None:
        """Re-hash on sign-in when the hashing parameters changed (sessions are kept)."""
        await self._run(
            self._transaction,
            lambda c: c.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id)),
        )

    # ── sessions ──────────────────────────────────────────────────────────────

    async def create_session(self, user_id: str, ttl: timedelta) -> tuple[str, datetime]:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        expires = now + ttl
        await self._run(
            self._transaction,
            lambda c: c.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (hash_token(token), user_id, format_time(now), format_time(expires)),
            ),
        )
        return token, expires

    async def session_user(self, token: str) -> dict | None:
        """The signed-in user for a session token, or None (unknown or expired session). Disabled
        users are returned with ``active = 0`` so the caller can say so."""
        rows = await self._run(
            self._read,
            "SELECT u.id, u.username, u.active FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > ?",
            (hash_token(token), format_time(self._clock())),
        )
        return dict(rows[0]) if rows else None

    async def end_session(self, token: str) -> None:
        await self._run(
            self._transaction, lambda c: c.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
        )

    # ── rate limits (sliding window over persisted events) ────────────────────

    async def hit(self, key: str, limit: int, window_seconds: float) -> float | None:
        """Record one event for ``key`` if fewer than ``limit`` happened in the last window.
        Returns None if allowed, otherwise the seconds until the next event would be allowed."""
        now = self._clock().timestamp()

        def work(c: sqlite3.Connection) -> float | None:
            since = now - window_seconds
            c.execute("DELETE FROM rate_events WHERE key = ? AND at <= ?", (key, since))
            rows = c.execute("SELECT at FROM rate_events WHERE key = ? ORDER BY at", (key,)).fetchall()
            if len(rows) >= limit:
                return max(1.0, rows[len(rows) - limit]["at"] + window_seconds - now)
            c.execute("INSERT INTO rate_events (key, at) VALUES (?, ?)", (key, now))
            return None

        return await self._run(self._transaction, work)

    # ── daily page quota and active-job slots ────────────────────────────────

    async def reserve(
        self,
        *,
        user_id: str,
        owner: str,
        pages: int,
        limits: Limits,
        job_document: dict,
        idem_key: str | None,
    ) -> Reservation:
        """In one transaction: reuse the job of a repeated request (same Idempotency-Key, still
        processing or done), or check the daily page quota, the user's and the global active-job
        caps, then charge the pages, take a slot and store the job document. Nothing is written
        unless every check passes."""
        now = self._clock()
        day = utc_day(now)
        stamp = format_time(now)

        def work(c: sqlite3.Connection) -> Reservation:
            if idem_key:
                row = c.execute(
                    "SELECT d.id FROM page_charges p JOIN documents d ON d.id = p.job_id "
                    "WHERE p.user_id = ? AND p.idem_key = ? AND json_extract(d.body, '$.owner') = ? "
                    "AND json_extract(d.body, '$.status') IN ('processing', 'done') "
                    "AND json_extract(d.body, '$.expires_at') > ? ORDER BY p.created_at DESC LIMIT 1",
                    (user_id, idem_key, owner, stamp),
                ).fetchone()
                if row:
                    return Reservation("existing", job_id=row["id"])
            used = c.execute(
                "SELECT COALESCE(SUM(pages), 0) FROM page_charges WHERE user_id = ? AND day = ?", (user_id, day)
            ).fetchone()[0]
            active = c.execute(
                "SELECT COUNT(*) FROM job_slots WHERE user_id = ? AND released_at IS NULL", (user_id,)
            ).fetchone()[0]
            if used + pages > limits.daily_pages:
                return Reservation("quota", pages_used=used, active_jobs=active)
            if active >= limits.max_active_jobs:
                return Reservation("active", pages_used=used, active_jobs=active)
            if limits.max_active_global is not None:
                total = c.execute("SELECT COUNT(*) FROM job_slots WHERE released_at IS NULL").fetchone()[0]
                if total >= limits.max_active_global:
                    return Reservation("busy", pages_used=used, active_jobs=active)
            job_id = job_document["id"]
            c.execute(
                "INSERT INTO page_charges (job_id, user_id, day, pages, idem_key, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (job_id, user_id, day, pages, idem_key, stamp),
            )
            c.execute("INSERT INTO job_slots (job_id, user_id, created_at) VALUES (?, ?, ?)", (job_id, user_id, stamp))
            c.execute("INSERT INTO documents (id, body) VALUES (?, ?)", (job_id, json.dumps(job_document)))
            return Reservation("reserved", job_id=job_id, pages_used=used + pages, active_jobs=active + 1)

        return await self._run(self._transaction, work)

    async def refund(self, job_id: str) -> None:
        """Give the pages back and free the slot: only when the OCR service provably never got the job."""

        def work(c: sqlite3.Connection) -> None:
            c.execute("DELETE FROM page_charges WHERE job_id = ?", (job_id,))
            c.execute("DELETE FROM job_slots WHERE job_id = ?", (job_id,))

        await self._run(self._transaction, work)

    async def release(self, job_id: str) -> bool:
        """Free a job's slot once the job is known to be finished (or can no longer run)."""
        changed = await self._run(
            self._transaction,
            lambda c: c.execute(
                "UPDATE job_slots SET released_at = ? WHERE job_id = ? AND released_at IS NULL",
                (format_time(self._clock()), job_id),
            ).rowcount,
        )
        return changed > 0

    async def set_slot_service_job(self, job_id: str, service_job_id: str) -> None:
        await self._run(
            self._transaction,
            lambda c: c.execute("UPDATE job_slots SET service_job_id = ? WHERE job_id = ?", (service_job_id, job_id)),
        )

    async def active_slots(self) -> list[dict]:
        rows = await self._run(self._read, "SELECT * FROM job_slots WHERE released_at IS NULL")
        return [dict(r) for r in rows]

    async def usage(self, user_id: str) -> tuple[int, int, datetime]:
        """(pages used today, active jobs, when today's quota resets) for one user."""
        now = self._clock()
        rows = await self._run(
            self._read,
            "SELECT (SELECT COALESCE(SUM(pages), 0) FROM page_charges WHERE user_id = ? AND day = ?) AS used, "
            "(SELECT COUNT(*) FROM job_slots WHERE user_id = ? AND released_at IS NULL) AS active",
            (user_id, utc_day(now), user_id),
        )
        return rows[0]["used"], rows[0]["active"], next_utc_midnight(now)

    # ── housekeeping (run by the retention sweeper) ──────────────────────────

    async def prune(self, *, rate_window_seconds: float) -> dict:
        """Drop records no longer needed for any limit: expired sessions, old rate events, page
        charges from before yesterday (UTC), released slots older than two days."""
        now = self._clock()

        def work(c: sqlite3.Connection) -> dict:
            return {
                "sessions": c.execute("DELETE FROM sessions WHERE expires_at <= ?", (format_time(now),)).rowcount,
                "rate_events": c.execute(
                    "DELETE FROM rate_events WHERE at <= ?", (now.timestamp() - rate_window_seconds * 2,)
                ).rowcount,
                "page_charges": c.execute(
                    "DELETE FROM page_charges WHERE day < ?", (utc_day(now - timedelta(days=1)),)
                ).rowcount,
                "job_slots": c.execute(
                    "DELETE FROM job_slots WHERE released_at IS NOT NULL AND released_at <= ?",
                    (format_time(now - timedelta(days=2)),),
                ).rowcount,
            }

        return await self._run(self._transaction, work)


def utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
