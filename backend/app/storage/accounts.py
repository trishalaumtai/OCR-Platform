"""Accounts and usage accounting: users, sign-in sessions, rate-limit events, daily page charges,
processing slots and the job queue's claim/retry steps (see docs/ACCESS_CONTROL.md).

These are operational records, so they are ordinary relational tables in the same PostgreSQL
database as the document store. OCR results themselves stay nested JSON documents
(storage/documents.py).

Every check-and-write that enforces a limit runs in one transaction that first takes an advisory
lock on what it checks (``Database.transaction(lock=...)``):

- ``owner:<owner>``: a user's daily quota, queue length, batch totals and idempotency keys
  (``reserve``, ``retry``, and deleting a batch);
- ``rate:<key>``: one rate-limit window (``hit``);
- ``dispatcher``: the global and per-user processing caps (``claim_next``).

So two requests can never both take the last page of a quota or the last job slot, while unrelated
users never wait for each other. Like the document store, the stores' calls run in worker threads
(``asyncio.to_thread``) on the shared connection pool.

Page charges are deliberately separate from documents: deleting a document, or its 24-hour expiry,
never gives pages back, except for a document that was still waiting in the queue (it never reached
the OCR service) or that provably never reached it (``refund``). A charge is keyed by job id, so a
retry or a restart can never charge the same document twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from psycopg import Cursor
from psycopg.types.json import Jsonb

from .connections import Database
from .documents import format_time, json_safe, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    active        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL
);
-- Usernames are unique whatever their case ("Alice" and "alice" are the same account).
CREATE UNIQUE INDEX IF NOT EXISTS users_username_ci ON users (lower(username));
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,           -- sha256 of the cookie value; the token itself is never stored
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_by_user ON sessions (user_id);
CREATE TABLE IF NOT EXISTS rate_events (
    key  TEXT NOT NULL,                     -- e.g. 'ocr-ip:203.0.113.9', 'ocr-user:<id>', 'login-ip:...'
    at   DOUBLE PRECISION NOT NULL          -- seconds since the epoch
);
CREATE INDEX IF NOT EXISTS rate_events_by_key ON rate_events (key, at);
CREATE TABLE IF NOT EXISTS page_charges (
    job_id     TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    day        DATE NOT NULL,               -- UTC date
    pages      INTEGER NOT NULL CHECK (pages > 0),
    idem_key   TEXT,                        -- the client's Idempotency-Key, if it sent one
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS page_charges_by_user_day ON page_charges (user_id, day);
CREATE INDEX IF NOT EXISTS page_charges_by_idem ON page_charges (user_id, idem_key);
CREATE TABLE IF NOT EXISTS job_slots (
    job_id          TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    service_job_id  TEXT,                   -- set when the OCR service queued the job (long documents)
    created_at      TIMESTAMPTZ NOT NULL,
    released_at     TIMESTAMPTZ             -- NULL while the job may still be running upstream
);
CREATE INDEX IF NOT EXISTS job_slots_active ON job_slots (user_id) WHERE released_at IS NULL;
"""


def utc_day(moment: datetime) -> date:
    return moment.astimezone(timezone.utc).date()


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


class AccountStore:
    def __init__(self, database: Database, *, clock: Callable[[], datetime] = utcnow) -> None:
        self.database = database
        self._clock = clock

    def prepare(self) -> None:
        self.database.prepare(SCHEMA)

    def now(self) -> datetime:
        return self._clock()

    # ── plumbing ──────────────────────────────────────────────────────────────

    def _transaction(self, work: Callable[[Cursor], Any], *, lock: str | None = None) -> Any:
        return self.database.run(work, lock=lock)

    def _read(self, query: str, params: tuple = ()) -> list[dict]:
        return self.database.execute(query, params)

    async def _run(self, function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        return await asyncio.to_thread(function, *args, **kwargs)

    @staticmethod
    def _rowcount(cursor: Cursor, query: str, params: tuple) -> int:
        cursor.execute(query, params)
        return cursor.rowcount

    # ── users (provisioned by an administrator: scripts/users.py) ─────────────

    def create_user(self, username: str, password_hash: str) -> str:
        user_id = uuid.uuid4().hex
        self._read(
            "INSERT INTO users (id, username, password_hash, active, created_at) VALUES (%s, %s, %s, TRUE, %s)",
            (user_id, username, password_hash, self._clock()),
        )
        return user_id

    def find_user(self, username: str) -> dict | None:
        rows = self._read("SELECT * FROM users WHERE lower(username) = lower(%s)", (username,))
        return rows[0] if rows else None

    def list_users(self) -> list[dict]:
        return self._read("SELECT id, username, active, created_at FROM users ORDER BY lower(username)")

    def set_active(self, username: str, active: bool) -> bool:
        def work(c: Cursor) -> bool:
            changed = self._rowcount(c, "UPDATE users SET active = %s WHERE lower(username) = lower(%s)", (active, username))
            if changed and not active:  # disabling signs the user out everywhere
                c.execute(
                    "DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE lower(username) = lower(%s))",
                    (username,),
                )
            return changed > 0

        return self._transaction(work)

    def set_password(self, username: str, password_hash: str) -> bool:
        def work(c: Cursor) -> bool:
            changed = self._rowcount(
                c, "UPDATE users SET password_hash = %s WHERE lower(username) = lower(%s)", (password_hash, username)
            )
            if changed:  # a new password ends every existing session
                c.execute(
                    "DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE lower(username) = lower(%s))",
                    (username,),
                )
            return changed > 0

        return self._transaction(work)

    async def find_user_async(self, username: str) -> dict | None:
        return await self._run(self.find_user, username)

    async def update_password_hash(self, user_id: str, password_hash: str) -> None:
        """Re-hash on sign-in when the hashing parameters changed (sessions are kept)."""
        await self._run(self._read, "UPDATE users SET password_hash = %s WHERE id = %s", (password_hash, user_id))

    # ── sessions ──────────────────────────────────────────────────────────────

    async def create_session(self, user_id: str, ttl: timedelta) -> tuple[str, datetime]:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        expires = now + ttl
        await self._run(
            self._read,
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (%s, %s, %s, %s)",
            (hash_token(token), user_id, now, expires),
        )
        return token, expires

    async def session_user(self, token: str) -> dict | None:
        """The signed-in user for a session token, or None (unknown or expired session). Disabled
        users are returned with ``active = False`` so the caller can say so."""
        rows = await self._run(
            self._read,
            "SELECT u.id, u.username, u.active FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = %s AND s.expires_at > %s",
            (hash_token(token), self._clock()),
        )
        return rows[0] if rows else None

    async def end_session(self, token: str) -> None:
        await self._run(self._read, "DELETE FROM sessions WHERE token_hash = %s", (hash_token(token),))

    # ── rate limits (sliding window over persisted events) ────────────────────

    async def hit(self, key: str, limit: int, window_seconds: float) -> float | None:
        """Record one event for ``key`` if fewer than ``limit`` happened in the last window.
        Returns None if allowed, otherwise the seconds until the next event would be allowed."""
        now = self._clock().timestamp()

        def work(c: Cursor) -> float | None:
            since = now - window_seconds
            c.execute("DELETE FROM rate_events WHERE key = %s AND at <= %s", (key, since))
            c.execute("SELECT at FROM rate_events WHERE key = %s ORDER BY at", (key,))
            rows = c.fetchall()
            if len(rows) >= limit:
                return max(1.0, rows[len(rows) - limit]["at"] + window_seconds - now)
            c.execute("INSERT INTO rate_events (key, at) VALUES (%s, %s)", (key, now))
            return None

        return await self._run(self._transaction, work, lock=f"rate:{key}")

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

        def work(c: Cursor) -> Reservation:
            if idem_key:
                c.execute(
                    "SELECT d.id FROM page_charges p JOIN documents d ON d.id = p.job_id "
                    "WHERE p.user_id = %s AND p.idem_key = %s AND d.body->>'owner' = %s "
                    "AND d.body->>'status' IN ('queued', 'processing', 'done') "
                    "AND d.body->>'expires_at' > %s ORDER BY p.created_at DESC LIMIT 1",
                    (user_id, idem_key, owner, stamp),
                )
                row = c.fetchone()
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
                "INSERT INTO page_charges (job_id, user_id, day, pages, idem_key, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (job_id, user_id, day, pages, idem_key, now),
            )
            c.execute("INSERT INTO documents (id, body) VALUES (%s, %s)", (job_id, Jsonb(json_safe(job_document))))
            if batch_id:  # the batch lasts as long as its newest document
                c.execute(
                    "UPDATE batches SET body = jsonb_set(body, '{expires_at}', to_jsonb(%s::text)) "
                    "WHERE id = %s AND body->>'expires_at' < %s",
                    (job_document["expires_at"], batch_id, job_document["expires_at"]),
                )
            return Reservation("reserved", job_id=job_id, pages_used=used + pages, open_jobs=open_jobs + 1)

        return await self._run(self._transaction, work, lock=f"owner:{owner}")

    @staticmethod
    def _pages_used(c: Cursor, user_id: str, day: date) -> int:
        c.execute(
            "SELECT COALESCE(SUM(pages), 0)::bigint AS used FROM page_charges WHERE user_id = %s AND day = %s",
            (user_id, day),
        )
        return c.fetchone()["used"]

    @staticmethod
    def _open_jobs(c: Cursor, owner: str) -> int:
        c.execute(
            "SELECT COUNT(*) AS n FROM documents WHERE body->>'owner' = %s "
            "AND body->>'status' IN ('queued', 'processing')",
            (owner,),
        )
        return c.fetchone()["n"]

    @staticmethod
    def _batch_totals(c: Cursor, batch_id: str, stamp: str) -> dict:
        c.execute(
            "SELECT COUNT(*) AS documents, "
            "COALESCE(SUM((body->'file'->>'size_bytes')::bigint), 0)::bigint AS size_bytes, "
            "COALESCE(SUM((body->>'pages')::int), 0)::bigint AS pages FROM documents "
            "WHERE body->>'batch_id' = %s AND body->>'expires_at' > %s",
            (batch_id, stamp),
        )
        return dict(c.fetchone())

    async def claim_next(self, limits: Limits, *, now: datetime | None = None) -> dict | None:
        """Start the next waiting document, if the platform and its owner have a free processing slot.

        In one transaction: the oldest queued job whose owner runs fewer than ``max_active_jobs``
        documents (so one user's big batch cannot hold back everyone else) becomes ``processing``,
        takes a slot and counts one more attempt. Returns the job, or None if nothing can start now.
        ``now`` is the document store's time (job timestamps and expiry are in its clock).
        """
        moment = now or self._clock()
        stamp = format_time(moment)

        def work(c: Cursor) -> dict | None:
            if limits.max_active_global is not None:
                c.execute("SELECT COUNT(*) AS n FROM job_slots WHERE released_at IS NULL")
                if c.fetchone()["n"] >= limits.max_active_global:
                    return None
            # Per user, documents still being processed count (also deleted ones: the service has no
            # cancel, so it is still working on them). A slot kept after a failure
            # (a timeout, a restart mid-request: the service may still be working) counts towards
            # the global cap, which protects the OCR service, but does not hold up the user's queue.
            c.execute(
                "SELECT s.user_id FROM job_slots s LEFT JOIN documents d ON d.id = s.job_id "
                "WHERE s.released_at IS NULL AND (d.id IS NULL OR d.body->>'status' = 'processing') "
                "GROUP BY s.user_id HAVING COUNT(*) >= %s",
                (limits.max_active_jobs,),
            )
            busy = {row["user_id"] for row in c.fetchall()}
            c.execute(
                "SELECT body FROM documents WHERE body->>'status' = 'queued' AND body->>'user_id' IS NOT NULL "
                "AND body->>'expires_at' > %s ORDER BY body->>'queued_at', body->>'created_at'",
                (stamp,),
            )
            for row in c.fetchall():
                job = row["body"]
                if job.get("user_id") in busy:
                    continue
                attempts = job.get("attempts", 0) + 1
                changes = {"status": "processing", "started_at": stamp, "updated_at": stamp, "attempts": attempts}
                c.execute(
                    "UPDATE documents SET body = body || %s WHERE id = %s AND body->>'status' = 'queued'",
                    (Jsonb(changes), job["id"]),
                )
                if c.rowcount == 0:  # deleted (or changed) since it was read: try the next one
                    continue
                # A retried job may have an old, released slot row: replace it.
                c.execute(
                    "INSERT INTO job_slots (job_id, user_id, service_job_id, created_at, released_at) "
                    "VALUES (%s, %s, NULL, %s, NULL) ON CONFLICT (job_id) DO UPDATE SET "
                    "user_id = EXCLUDED.user_id, service_job_id = NULL, created_at = EXCLUDED.created_at, "
                    "released_at = NULL",
                    (job["id"], job.get("user_id"), moment),
                )
                job.update(changes)
                return job
            return None

        return await self._run(self._transaction, work, lock="dispatcher")

    async def retry(self, *, job_id: str, user_id: str, owner: str, limits: Limits) -> Reservation:
        """Put a failed document back in the queue, in one transaction.

        Its pages are charged once per job: a retry after the OCR service got the document reuses
        that charge; only a document whose pages were given back (it never reached the service) is
        charged again, against today's quota. At most ``max_job_attempts`` tries in total."""
        now = self._clock()
        stamp = format_time(now)
        day = utc_day(now)

        def work(c: Cursor) -> Reservation:
            c.execute(
                "SELECT body FROM documents WHERE id = %s AND body->>'owner' = %s AND body->>'expires_at' > %s "
                "FOR UPDATE",
                (job_id, owner, stamp),
            )
            row = c.fetchone()
            if row is None:
                return Reservation("missing")
            job = row["body"]
            if job["status"] != "failed" or not (job.get("file") or {}).get("stored_as"):
                return Reservation("not_retryable", job_id=job_id)
            if job.get("attempts", 1) >= limits.max_job_attempts:
                return Reservation("attempts", job_id=job_id)
            c.execute("SELECT 1 FROM job_slots WHERE job_id = %s AND released_at IS NULL", (job_id,))
            if c.fetchone():  # e.g. after a timeout the service may still be working on the first try
                return Reservation("still_running", job_id=job_id)
            used = self._pages_used(c, user_id, day)
            open_jobs = self._open_jobs(c, owner)
            if open_jobs >= limits.max_queued_jobs:
                return Reservation("queue_full", pages_used=used, open_jobs=open_jobs)
            c.execute("SELECT 1 FROM page_charges WHERE job_id = %s", (job_id,))
            if not c.fetchone():
                pages = job.get("pages") or 1
                if used + pages > limits.daily_pages:
                    return Reservation("quota", pages_used=used, open_jobs=open_jobs)
                c.execute(
                    "INSERT INTO page_charges (job_id, user_id, day, pages, idem_key, created_at) "
                    "VALUES (%s, %s, %s, %s, NULL, %s)",
                    (job_id, user_id, day, pages, now),
                )
            changes = {"status": "queued", "error": None, "queued_at": stamp, "started_at": None, "updated_at": stamp}
            c.execute("UPDATE documents SET body = body || %s WHERE id = %s", (Jsonb(changes), job_id))
            return Reservation("reserved", job_id=job_id)

        return await self._run(self._transaction, work, lock=f"owner:{owner}")

    async def refund(self, job_id: str) -> None:
        """Give the pages back and free the slot: only when the OCR service provably never got the job."""

        def work(c: Cursor) -> None:
            c.execute("DELETE FROM page_charges WHERE job_id = %s", (job_id,))
            c.execute("DELETE FROM job_slots WHERE job_id = %s", (job_id,))

        await self._run(self._transaction, work)

    async def release(self, job_id: str) -> bool:
        """Free a job's slot once the job is known to be finished (or can no longer run)."""
        changed = await self._run(
            self._transaction,
            lambda c: self._rowcount(
                c, "UPDATE job_slots SET released_at = %s WHERE job_id = %s AND released_at IS NULL",
                (self._clock(), job_id),
            ),
        )
        return changed > 0

    async def set_slot_service_job(self, job_id: str, service_job_id: str) -> None:
        await self._run(self._read, "UPDATE job_slots SET service_job_id = %s WHERE job_id = %s", (service_job_id, job_id))

    async def active_slots(self) -> list[dict]:
        return await self._run(self._read, "SELECT * FROM job_slots WHERE released_at IS NULL")

    async def usage(self, user_id: str) -> tuple[int, int, int, datetime]:
        """(pages used today, documents processing, documents waiting, when today's quota resets)."""
        now = self._clock()
        rows = await self._run(
            self._read,
            "SELECT (SELECT COALESCE(SUM(pages), 0)::bigint FROM page_charges WHERE user_id = %s AND day = %s) AS used, "
            "(SELECT COUNT(*) FROM job_slots WHERE user_id = %s AND released_at IS NULL) AS active, "
            "(SELECT COUNT(*) FROM documents WHERE body->>'user_id' = %s AND body->>'status' = 'queued') AS queued",
            (user_id, utc_day(now), user_id, user_id),
        )
        return rows[0]["used"], rows[0]["active"], rows[0]["queued"], next_utc_midnight(now)

    # ── housekeeping (run by the retention sweeper) ──────────────────────────

    async def prune(self, *, rate_window_seconds: float) -> dict:
        """Drop records no longer needed for any limit: expired sessions, old rate events, page
        charges from before yesterday (UTC), released slots older than two days."""
        now = self._clock()

        def work(c: Cursor) -> dict:
            return {
                "sessions": self._rowcount(c, "DELETE FROM sessions WHERE expires_at <= %s", (now,)),
                "rate_events": self._rowcount(
                    c, "DELETE FROM rate_events WHERE at <= %s", (now.timestamp() - rate_window_seconds * 2,)
                ),
                "page_charges": self._rowcount(
                    c, "DELETE FROM page_charges WHERE day < %s", (utc_day(now - timedelta(days=1)),)
                ),
                "job_slots": self._rowcount(
                    c, "DELETE FROM job_slots WHERE released_at IS NOT NULL AND released_at <= %s",
                    (now - timedelta(days=2),),
                ),
            }

        return await self._run(self._transaction, work)


def utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
