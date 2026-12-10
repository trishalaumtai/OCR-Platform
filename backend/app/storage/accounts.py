"""Accounts and usage accounting: users, sign-in sessions, rate-limit events, daily page charges,
processing slots and the job queue's claim/retry steps (see docs/ACCESS_CONTROL.md).

These are operational records, so they are ordinary relational tables in the same SQLite file as the
document store. OCR results themselves stay nested JSON documents (storage/documents.py).

Every check-and-write that enforces a limit runs inside one ``BEGIN IMMEDIATE`` transaction, so two
requests can never both take the last page of a quota or the last job slot. Like the document store,
this uses plain ``sqlite3`` with one reused connection per worker thread, run through
``asyncio.to_thread``.

Page charges are deliberately separate from documents: deleting a document, or its 24-hour expiry,
never gives pages back, except for a document that was still waiting in the queue (it never reached
the OCR service) or that provably never reached it (``refund``). A charge is keyed by job id, so a
retry or a restart can never charge the same document twice.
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
    max_active_jobs: int  # running at once, per user (more wait in the queue)
    max_active_global: int | None  # running at once, everyone together (None = no cap)
    max_queued_jobs: int = 20  # waiting + running, per user
    max_files_per_batch: int = 10
    max_batch_bytes: int = 500 * 1024 * 1024
    max_batch_pages: int = 500
    max_job_attempts: int = 3


@dataclass(frozen=True)
class Reservation:
    """The outcome of ``reserve`` or ``retry``. ``status`` is one of: reserved, existing, quota,
    queue_full, batch_files, batch_size, batch_pages, attempts, not_retryable, still_running."""

    status: str
    job_id: str | None = None
    pages_used: int = 0
    active_jobs: int = 0
    open_jobs: int = 0
    batch: dict | None = None  # the batch's totals, for batch refusals


# A job counts against the per-user queue while it waits or runs.
_OPEN = "json_extract(body, '$.status') IN ('queued', 'processing')"


class AccountStore:
    def __init__(self, path: Path | str, *, clock: Callable[[], datetime] = utcnow) -> None:
        self.path = Path(path)
        self._clock = clock
        self._connections = ThreadConnections(self._open_connection)

    def prepare(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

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

    def _connect(self):  # noqa: ANN202
        """This thread's connection (storage/connections.py), never inside a transaction."""
        return self._connections.use()

    def _transaction(self, work: Callable[[sqlite3.Connection], Any]) -> Any:
        with self._connect() as connection:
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
        with self._connect() as connection:
            return connection.execute(sql, params).fetchall()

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
        waiting, running or done), or check the daily page quota, the user's queue and the batch
        limits, then charge the pages and store the job document as ``queued``. Nothing is written
        unless every check passes. No processing slot is taken here: the dispatcher claims one
        (``claim_next``) when the user and the platform have room, so a busy user's documents wait
        in the queue instead of being refused."""
        now = self._clock()
        day = utc_day(now)
        stamp = format_time(now)

        def work(c: sqlite3.Connection) -> Reservation:
            if idem_key:
                row = c.execute(
                    "SELECT d.id FROM page_charges p JOIN documents d ON d.id = p.job_id "
                    "WHERE p.user_id = ? AND p.idem_key = ? AND json_extract(d.body, '$.owner') = ? "
                    "AND json_extract(d.body, '$.status') IN ('queued', 'processing', 'done') "
                    "AND json_extract(d.body, '$.expires_at') > ? ORDER BY p.created_at DESC LIMIT 1",
                    (user_id, idem_key, owner, stamp),
                ).fetchone()
                if row:
                    return Reservation("existing", job_id=row["id"])
            used = self._pages_used(c, user_id, day)
            open_jobs = self._open_jobs(c, owner)
            if used + pages > limits.daily_pages:
                return Reservation("quota", pages_used=used, open_jobs=open_jobs)
            if open_jobs >= limits.max_queued_jobs:
                return Reservation("queue_full", pages_used=used, open_jobs=open_jobs)
            batch_id = job_document.get("batch_id")
            if batch_id:
                totals = self._batch_totals(c, batch_id, stamp)
                size = job_document["file"]["size_bytes"]
                if totals["documents"] >= limits.max_files_per_batch:
                    return Reservation("batch_files", batch=totals)
                if totals["size_bytes"] + size > limits.max_batch_bytes:
                    return Reservation("batch_size", batch=totals)
                if totals["pages"] + pages > limits.max_batch_pages:
                    return Reservation("batch_pages", batch=totals)
            job_id = job_document["id"]
            c.execute(
                "INSERT INTO page_charges (job_id, user_id, day, pages, idem_key, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (job_id, user_id, day, pages, idem_key, stamp),
            )
            c.execute("INSERT INTO documents (id, body) VALUES (?, ?)", (job_id, json.dumps(job_document)))
            if batch_id:  # the batch lasts as long as its newest document
                c.execute(
                    "UPDATE batches SET body = json_set(body, '$.expires_at', ?) WHERE id = ? "
                    "AND json_extract(body, '$.expires_at') < ?",
                    (job_document["expires_at"], batch_id, job_document["expires_at"]),
                )
            return Reservation("reserved", job_id=job_id, pages_used=used + pages, open_jobs=open_jobs + 1)

        return await self._run(self._transaction, work)

    @staticmethod
    def _pages_used(c: sqlite3.Connection, user_id: str, day: str) -> int:
        return c.execute(
            "SELECT COALESCE(SUM(pages), 0) FROM page_charges WHERE user_id = ? AND day = ?", (user_id, day)
        ).fetchone()[0]

    @staticmethod
    def _open_jobs(c: sqlite3.Connection, owner: str) -> int:
        return c.execute(
            f"SELECT COUNT(*) FROM documents WHERE json_extract(body, '$.owner') = ? AND {_OPEN}", (owner,)
        ).fetchone()[0]

    @staticmethod
    def _batch_totals(c: sqlite3.Connection, batch_id: str, stamp: str) -> dict:
        row = c.execute(
            "SELECT COUNT(*) AS documents, COALESCE(SUM(json_extract(body, '$.file.size_bytes')), 0) AS size_bytes, "
            "COALESCE(SUM(json_extract(body, '$.pages')), 0) AS pages FROM documents "
            "WHERE json_extract(body, '$.batch_id') = ? AND json_extract(body, '$.expires_at') > ?",
            (batch_id, stamp),
        ).fetchone()
        return dict(row)

    async def claim_next(self, limits: Limits, *, now: datetime | None = None) -> dict | None:
        """Start the next waiting document, if the platform and its owner have a free processing slot.

        In one transaction: the oldest queued job whose owner runs fewer than ``max_active_jobs``
        documents (so one user's big batch cannot hold back everyone else) becomes ``processing``,
        takes a slot and counts one more attempt. Returns the job, or None if nothing can start now.
        ``now`` is the document store's time (job timestamps and expiry are in its clock).
        """
        stamp = format_time(now or self._clock())

        def work(c: sqlite3.Connection) -> dict | None:
            if limits.max_active_global is not None:
                running = c.execute("SELECT COUNT(*) FROM job_slots WHERE released_at IS NULL").fetchone()[0]
                if running >= limits.max_active_global:
                    return None
            # Per user, documents still being processed count (also deleted ones: the service has no
            # cancel, so it is still working on them). A slot kept after a failure
            # (a timeout, a restart mid-request: the service may still be working) counts towards
            # the global cap, which protects the OCR service, but does not hold up the user's queue.
            busy = {
                row["user_id"]
                for row in c.execute(
                    "SELECT s.user_id FROM job_slots s LEFT JOIN documents d ON d.id = s.job_id "
                    "WHERE s.released_at IS NULL "
                    "AND (d.id IS NULL OR json_extract(d.body, '$.status') = 'processing') "
                    "GROUP BY s.user_id HAVING COUNT(*) >= ?",
                    (limits.max_active_jobs,),
                )
            }
            for row in c.execute(
                "SELECT body FROM documents WHERE json_extract(body, '$.status') = 'queued' "
                "AND json_extract(body, '$.user_id') IS NOT NULL "
                "AND json_extract(body, '$.expires_at') > ? ORDER BY json_extract(body, '$.queued_at'), "
                "json_extract(body, '$.created_at')",
                (stamp,),
            ).fetchall():
                job = json.loads(row["body"])
                if job.get("user_id") in busy:
                    continue
                job.update(status="processing", started_at=stamp, updated_at=stamp, attempts=job.get("attempts", 0) + 1)
                c.execute(
                    "UPDATE documents SET body = json_set(body, '$.status', 'processing', '$.started_at', ?, "
                    "'$.updated_at', ?, '$.attempts', ?) WHERE id = ? AND json_extract(body, '$.status') = 'queued'",
                    (stamp, stamp, job["attempts"], job["id"]),
                )
                # A retried job may have an old, released slot row: replace it.
                c.execute(
                    "INSERT OR REPLACE INTO job_slots (job_id, user_id, service_job_id, created_at, released_at) "
                    "VALUES (?, ?, NULL, ?, NULL)",
                    (job["id"], job.get("user_id"), stamp),
                )
                return job
            return None

        return await self._run(self._transaction, work)

    async def retry(self, *, job_id: str, user_id: str, owner: str, limits: Limits) -> Reservation:
        """Put a failed document back in the queue, in one transaction.

        Its pages are charged once per job: a retry after the OCR service got the document reuses
        that charge; only a document whose pages were given back (it never reached the service) is
        charged again, against today's quota. At most ``max_job_attempts`` tries in total."""
        now = self._clock()
        stamp = format_time(now)
        day = utc_day(now)

        def work(c: sqlite3.Connection) -> Reservation:
            row = c.execute(
                "SELECT body FROM documents WHERE id = ? AND json_extract(body, '$.owner') = ? "
                "AND json_extract(body, '$.expires_at') > ?",
                (job_id, owner, stamp),
            ).fetchone()
            if row is None:
                return Reservation("missing")
            job = json.loads(row["body"])
            if job["status"] != "failed" or not (job.get("file") or {}).get("stored_as"):
                return Reservation("not_retryable", job_id=job_id)
            if job.get("attempts", 1) >= limits.max_job_attempts:
                return Reservation("attempts", job_id=job_id)
            held = c.execute(
                "SELECT 1 FROM job_slots WHERE job_id = ? AND released_at IS NULL", (job_id,)
            ).fetchone()
            if held:  # e.g. after a timeout the service may still be working on the first try
                return Reservation("still_running", job_id=job_id)
            used = self._pages_used(c, user_id, day)
            open_jobs = self._open_jobs(c, owner)
            if open_jobs >= limits.max_queued_jobs:
                return Reservation("queue_full", pages_used=used, open_jobs=open_jobs)
            charged = c.execute("SELECT 1 FROM page_charges WHERE job_id = ?", (job_id,)).fetchone()
            if not charged:
                pages = job.get("pages") or 1
                if used + pages > limits.daily_pages:
                    return Reservation("quota", pages_used=used, open_jobs=open_jobs)
                c.execute(
                    "INSERT INTO page_charges (job_id, user_id, day, pages, idem_key, created_at) VALUES (?, ?, ?, ?, NULL, ?)",
                    (job_id, user_id, day, pages, stamp),
                )
            c.execute(
                "UPDATE documents SET body = json_set(body, '$.status', 'queued', '$.error', NULL, "
                "'$.queued_at', ?, '$.started_at', NULL, '$.updated_at', ?) WHERE id = ?",
                (stamp, stamp, job_id),
            )
            return Reservation("reserved", job_id=job_id)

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

    async def usage(self, user_id: str) -> tuple[int, int, int, datetime]:
        """(pages used today, documents processing, documents waiting, when today's quota resets)."""
        now = self._clock()
        rows = await self._run(
            self._read,
            "SELECT (SELECT COALESCE(SUM(pages), 0) FROM page_charges WHERE user_id = ? AND day = ?) AS used, "
            "(SELECT COUNT(*) FROM job_slots WHERE user_id = ? AND released_at IS NULL) AS active, "
            "(SELECT COUNT(*) FROM documents WHERE json_extract(body, '$.user_id') = ? "
            "AND json_extract(body, '$.status') = 'queued') AS queued",
            (user_id, utc_day(now), user_id, user_id),
        )
        return rows[0]["used"], rows[0]["active"], rows[0]["queued"], next_utc_midnight(now)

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
