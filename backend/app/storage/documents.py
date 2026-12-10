"""The document store: every job, and every batch of jobs, is one JSON object in SQLite.

Layout (two tables of the same shape):

    documents(id TEXT PRIMARY KEY, body TEXT CHECK (json_valid(body)))
    batches  (id TEXT PRIMARY KEY, body TEXT CHECK (json_valid(body)))

A job's ``body`` is the whole job as one object (see ``new_job``): owner, status (queued ->
processing -> done | failed), goal, options, the stored file's details, page count, batch, attempts,
the OCR result, the user's corrections and the timestamps. A batch's ``body`` (``new_batch``) holds
only what its documents share: owner, goal and timestamps; its documents point to it with
``batch_id``, so its counts are always computed from them, never kept twice. Lookups that
need to be fast ("this user's documents", "jobs still processing", "expired jobs", "which job
returned this picture") use indexes on fields *inside* the JSON (``json_extract``), so there are no
extra columns or tables to keep in step.

Writes that change one part of a job use ``json_set`` in a single UPDATE, and status changes are
conditional (only a job still ``processing`` can complete or fail). Two writers therefore never
overwrite each other's changes, and no read-modify-write cycle is needed.

Plain ``sqlite3`` from the standard library, one reused connection per worker thread
(``storage/connections.py``), calls run in a worker thread (``asyncio.to_thread``): nothing is tied to an event loop, so request handlers, the background
tasks and the tests can all use the same store. WAL mode lets readers work while one writer writes.
Uploaded files are not stored here: they stay on disk (``storage/files.py``) and the job records
where (``file.stored_as``).
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .connections import ThreadConnections

SCHEMA_VERSION = 1
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"  # fixed width, so text order = time order

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id   TEXT PRIMARY KEY,
    body TEXT NOT NULL CHECK (json_valid(body))
);
CREATE INDEX IF NOT EXISTS documents_by_owner
    ON documents (json_extract(body, '$.owner'), json_extract(body, '$.created_at'));
CREATE INDEX IF NOT EXISTS documents_by_status
    ON documents (json_extract(body, '$.status'));
CREATE INDEX IF NOT EXISTS documents_by_expiry
    ON documents (json_extract(body, '$.expires_at'));
CREATE INDEX IF NOT EXISTS documents_by_result_job
    ON documents (json_extract(body, '$.result_job_id'));
CREATE INDEX IF NOT EXISTS documents_by_batch
    ON documents (json_extract(body, '$.batch_id'));
CREATE TABLE IF NOT EXISTS batches (
    id   TEXT PRIMARY KEY,
    body TEXT NOT NULL CHECK (json_valid(body))
);
CREATE INDEX IF NOT EXISTS batches_by_owner
    ON batches (json_extract(body, '$.owner'), json_extract(body, '$.created_at'));
"""

# The fields listed for "My documents": everything except the (possibly large) result.
_SUMMARY = "json_remove(body, '$.result', '$.corrections')"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def format_time(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def parse_time(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)


class DocumentStore:
    def __init__(
        self,
        path: Path | str,
        *,
        retention_seconds: float,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.path = Path(path)
        self.retention_seconds = retention_seconds
        self._clock = clock
        self._connections = ThreadConnections(self._open_connection)

    def close(self) -> None:
        """Close every connection the store has opened (at shutdown)."""
        self._connections.close()

    # ── set-up ────────────────────────────────────────────────────────────────

    def prepare(self) -> None:
        """Create the table and indexes, switch the file to WAL (once, at startup)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(_SCHEMA)
            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def _open_connection(self) -> sqlite3.Connection:
        # isolation_level=None: no hidden transactions; writes open BEGIN IMMEDIATE themselves.
        connection = sqlite3.connect(self.path, timeout=5.0, isolation_level=None, check_same_thread=False)
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA synchronous=NORMAL")
        return connection

    def _connect(self):  # noqa: ANN202 (a context manager yielding this thread's connection)
        return self._connections.use()

    def now(self) -> datetime:
        return self._clock()

    # ── low-level helpers (run in a worker thread) ───────────────────────────

    def _read(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self._connect() as connection:
            return connection.execute(sql, params).fetchall()

    def _write(self, sql: str, params: tuple = ()) -> int:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                changed = connection.execute(sql, params).rowcount
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            return changed

    async def _run(self, function: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(function, *args)

    # ── jobs ──────────────────────────────────────────────────────────────────

    def new_job(self, job_id: str, **fields: Any) -> dict:
        """A complete job object with its timestamps and defaults (not yet saved)."""
        now = self._clock()
        return {
            "v": SCHEMA_VERSION,
            "id": job_id,
            # queued -> processing -> done | failed (a failed job can be queued again: retry)
            "status": "queued",
            "created_at": format_time(now),
            "updated_at": format_time(now),
            "queued_at": format_time(now),
            "started_at": None,
            "completed_at": None,
            "attempts": 0,
            "batch_id": None,
            "pages": None,
            # Deleted this long after it was created, whatever happens to it in between.
            "expires_at": format_time(now + timedelta(seconds=self.retention_seconds)),
            "service_job_id": None,
            "result_job_id": None,
            "result": None,
            "corrections": {},
            "error": None,
            **fields,
        }

    async def create_job(self, job: dict) -> None:
        await self._run(
            self._write, "INSERT INTO documents (id, body) VALUES (?, ?)", (job["id"], json.dumps(job))
        )

    async def get_job(self, job_id: str, *, owner: str | None = None) -> dict | None:
        """A live job (not expired), or None. With ``owner``, only that user's job."""
        sql = "SELECT body FROM documents WHERE id = ? AND json_extract(body, '$.expires_at') > ?"
        params: tuple = (job_id, format_time(self._clock()))
        if owner is not None:
            sql += " AND json_extract(body, '$.owner') = ?"
            params += (owner,)
        rows = await self._run(self._read, sql, params)
        return json.loads(rows[0][0]) if rows else None

    async def find_by_result_job(self, result_job_id: str, *, owner: str) -> dict | None:
        """The user's live job whose OCR result carries this job id (pictures use it)."""
        rows = await self._run(
            self._read,
            f"SELECT {_SUMMARY} FROM documents WHERE json_extract(body, '$.result_job_id') = ? "
            "AND json_extract(body, '$.owner') = ? AND json_extract(body, '$.expires_at') > ? LIMIT 1",
            (result_job_id, owner, format_time(self._clock())),
        )
        return json.loads(rows[0][0]) if rows else None

    async def list_jobs(self, owner: str) -> list[dict]:
        """The user's live jobs, newest first, without results (for "My documents")."""
        rows = await self._run(
            self._read,
            f"SELECT {_SUMMARY} FROM documents WHERE json_extract(body, '$.owner') = ? "
            "AND json_extract(body, '$.expires_at') > ? ORDER BY json_extract(body, '$.created_at') DESC",
            (owner, format_time(self._clock())),
        )
        return [json.loads(row[0]) for row in rows]

    async def processing_jobs(self) -> list[dict]:
        """Jobs still waiting for the OCR service (the background poller checks these)."""
        rows = await self._run(
            self._read,
            f"SELECT {_SUMMARY} FROM documents WHERE json_extract(body, '$.status') = 'processing'",
        )
        return [json.loads(row[0]) for row in rows]

    async def fail_interrupted(self) -> int:
        """At startup: fail jobs a previous run left mid-request. A job without a service job id was a
        synchronous OCR request inside the old process, which cannot finish any more. (Jobs with a
        service job id are still checked by the poller: the OCR service may have finished them.)
        Assumes one backend process per database."""
        return await self._run(
            self._write,
            "UPDATE documents SET body = json_set(body, '$.status', 'failed', '$.error', json(?), '$.updated_at', ?) "
            "WHERE json_extract(body, '$.status') = 'processing' AND json_extract(body, '$.service_job_id') IS NULL",
            (json.dumps({"code": "job_not_submitted", "detail": "interrupted by a restart"}), format_time(self._clock())),
        )

    async def set_service_job(self, job_id: str, service_job_id: str) -> None:
        await self._run(
            self._write,
            "UPDATE documents SET body = json_set(body, '$.service_job_id', ?, '$.updated_at', ?) WHERE id = ?",
            (service_job_id, format_time(self._clock()), job_id),
        )

    async def complete_job(
        self, job_id: str, *, result: dict, result_job_id: str | None, mock_scenario: str | None = None
    ) -> bool:
        """Store the result. Only a job still processing can complete (first writer wins).
        ``mock_scenario``: the sample the mock client chose, if the job did not name one."""
        now = format_time(self._clock())
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = json_set(body, '$.status', 'done', '$.result', json(?), "
            "'$.result_job_id', ?, '$.completed_at', ?, '$.updated_at', ?, "
            "'$.mock_scenario', COALESCE(json_extract(body, '$.mock_scenario'), ?)) "
            "WHERE id = ? AND json_extract(body, '$.status') = 'processing'",
            (json.dumps(result), result_job_id, now, now, mock_scenario, job_id),
        )
        return changed > 0

    async def fail_job(self, job_id: str, code: str, *, detail: str | None = None, status: int | None = None) -> bool:
        """Mark a processing job failed. A finished job is never turned into a failure. ``status`` is
        the HTTP status the user gets when they ask for it (e.g. 504 after a timeout)."""
        error = {"code": code, "detail": detail, **({"status": status} if status else {})}
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = json_set(body, '$.status', 'failed', '$.error', json(?), '$.updated_at', ?) "
            "WHERE id = ? AND json_extract(body, '$.status') = 'processing'",
            (json.dumps(error), format_time(self._clock()), job_id),
        )
        return changed > 0

    async def save_corrections(self, job_id: str, *, owner: str, corrections: dict[str, str]) -> bool:
        """Replace the user's corrections of a finished job (one field, one atomic write)."""
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = json_set(body, '$.corrections', json(?), '$.updated_at', ?) "
            "WHERE id = ? AND json_extract(body, '$.owner') = ? AND json_extract(body, '$.status') = 'done' "
            "AND json_extract(body, '$.expires_at') > ?",
            (json.dumps(corrections), format_time(self._clock()), job_id, owner, format_time(self._clock())),
        )
        return changed > 0

    # ── batches ───────────────────────────────────────────────────────────────

    def new_batch(self, batch_id: str, **fields: Any) -> dict:
        now = self._clock()
        return {
            "v": SCHEMA_VERSION,
            "id": batch_id,
            "created_at": format_time(now),
            # Moved forward whenever a document is added (storage/accounts.py: reserve), so a batch
            # lasts as long as its newest document.
            "expires_at": format_time(now + timedelta(seconds=self.retention_seconds)),
            **fields,
        }

    async def create_batch(self, batch: dict) -> None:
        await self._run(
            self._write, "INSERT INTO batches (id, body) VALUES (?, ?)", (batch["id"], json.dumps(batch))
        )

    async def get_batch(self, batch_id: str, *, owner: str) -> dict | None:
        """The user's batch, or None (unknown, expired, deleted or someone else's)."""
        rows = await self._run(
            self._read,
            "SELECT body FROM batches WHERE id = ? AND json_extract(body, '$.owner') = ? "
            "AND json_extract(body, '$.expires_at') > ?",
            (batch_id, owner, format_time(self._clock())),
        )
        return json.loads(rows[0][0]) if rows else None

    async def list_batches(self, owner: str) -> list[dict]:
        """The user's live batches, newest first."""
        rows = await self._run(
            self._read,
            "SELECT body FROM batches WHERE json_extract(body, '$.owner') = ? AND json_extract(body, '$.expires_at') > ? "
            "ORDER BY json_extract(body, '$.created_at') DESC",
            (owner, format_time(self._clock())),
        )
        return [json.loads(row[0]) for row in rows]

    async def batch_jobs(self, batch_id: str, *, owner: str) -> list[dict]:
        """The batch's live documents, in upload order, without results."""
        rows = await self._run(
            self._read,
            f"SELECT {_SUMMARY} FROM documents WHERE json_extract(body, '$.batch_id') = ? "
            "AND json_extract(body, '$.owner') = ? AND json_extract(body, '$.expires_at') > ? "
            "ORDER BY json_extract(body, '$.created_at')",
            (batch_id, owner, format_time(self._clock())),
        )
        return [json.loads(row[0]) for row in rows]

    async def finish_batch_uploads(self, batch_id: str, *, owner: str) -> dict | None:
        changed = await self._run(
            self._write,
            "UPDATE batches SET body = json_set(body, '$.uploads_finished', json('true')) "
            "WHERE id = ? AND json_extract(body, '$.owner') = ?",
            (batch_id, owner),
        )
        return await self.get_batch(batch_id, owner=owner) if changed else None

    async def delete_batch(self, batch_id: str, *, owner: str) -> list[dict] | None:
        """Delete the user's batch and all its documents now. Returns the deleted documents (for
        their files and page refunds), or None if there was no such batch."""
        return await self._run(self._delete_batch, batch_id, owner)

    def _delete_batch(self, batch_id: str, owner: str) -> list[dict] | None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                found = connection.execute(
                    "SELECT 1 FROM batches WHERE id = ? AND json_extract(body, '$.owner') = ?", (batch_id, owner)
                ).fetchone()
                rows = []
                if found:
                    where = "json_extract(body, '$.batch_id') = ? AND json_extract(body, '$.owner') = ?"
                    rows = connection.execute(f"SELECT {_SUMMARY} FROM documents WHERE {where}", (batch_id, owner)).fetchall()
                    connection.execute(f"DELETE FROM documents WHERE {where}", (batch_id, owner))
                    connection.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        return [json.loads(row[0]) for row in rows] if found else None

    # ── deletion ──────────────────────────────────────────────────────────────

    async def delete_job(self, job_id: str, *, owner: str) -> dict | None:
        """Delete the user's job now. Returns what was deleted (so its file can be removed)."""
        return await self._run(self._delete_job, job_id, owner)

    def _delete_job(self, job_id: str, owner: str) -> dict | None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    f"SELECT {_SUMMARY} FROM documents WHERE id = ? AND json_extract(body, '$.owner') = ?",
                    (job_id, owner),
                ).fetchone()
                if row:
                    connection.execute("DELETE FROM documents WHERE id = ?", (job_id,))
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        return json.loads(row[0]) if row else None

    async def take_expired(self) -> list[dict]:
        """Delete every expired job that is no longer processing; returns them (for their files)."""
        return await self._run(self._take_expired, format_time(self._clock()))

    def _take_expired(self, now: str) -> list[dict]:
        where = "json_extract(body, '$.expires_at') <= ? AND json_extract(body, '$.status') != 'processing'"
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                rows = connection.execute(f"SELECT {_SUMMARY} FROM documents WHERE {where}", (now,)).fetchall()
                connection.execute(f"DELETE FROM documents WHERE {where}", (now,))
                # A batch goes once it has expired and none of its documents is left.
                connection.execute(
                    "DELETE FROM batches WHERE json_extract(body, '$.expires_at') <= ? AND NOT EXISTS "
                    "(SELECT 1 FROM documents d WHERE json_extract(d.body, '$.batch_id') = batches.id)",
                    (now,),
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        return [json.loads(row[0]) for row in rows]

    async def stored_paths(self) -> set[str]:
        """Every file location still referenced by a job (orphan clean-up keeps these)."""
        rows = await self._run(
            self._read,
            "SELECT json_extract(body, '$.file.stored_as') FROM documents "
            "WHERE json_extract(body, '$.file.stored_as') IS NOT NULL",
        )
        return {row[0] for row in rows}

    async def checkpoint(self) -> str:
        """Fold the WAL back into the database file (keeps it from growing)."""
        try:
            rows = await self._run(self._read, "PRAGMA wal_checkpoint(TRUNCATE)")
            return "ok" if rows and rows[0][0] == 0 else "busy"
        except sqlite3.Error:
            return "busy"
