"""The document store: every job, and every batch of jobs, is one nested JSON object in PostgreSQL.

Layout (three tables of the same shape):

    documents(id TEXT PRIMARY KEY, body JSONB NOT NULL)
    batches  (id TEXT PRIMARY KEY, body JSONB NOT NULL)
    exports  (id TEXT PRIMARY KEY, body JSONB NOT NULL)   background ZIP exports (see below)

A job's ``body`` is the whole job as one object (see ``new_job``): owner, status (queued ->
processing -> done | failed), goal, options, the stored file's details, page count, batch, attempts,
the OCR result (nested exactly as the OCR service returned it), the user's corrections and the
timestamps. A batch's ``body`` (``new_batch``) holds only what its documents share: owner, goal and
timestamps; its documents point to it with ``batch_id``, so its counts are always computed from
them, never kept twice. Lookups that need to be fast ("this user's documents", "jobs still
processing", "expired jobs", "which job returned this picture") use expression indexes on fields
*inside* the JSON (``body->>'owner'``), so there are no extra columns to keep in step.

Writes that change part of a job merge the changed top-level fields into the body in a single UPDATE
(``body || {...}``), and status changes are conditional (only a job still ``processing`` can complete
or fail). PostgreSQL re-checks the condition after waiting for a concurrent writer, so two writers
never overwrite each other's changes and no read-modify-write cycle is needed.

Times inside the JSON are ISO 8601 text of fixed width (``TIME_FORMAT``), so text order is time
order and they compare correctly in SQL. Uploaded files are not stored here: they stay on disk
(``storage/files.py``) and the job records where (``file.stored_as``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.types.json import Jsonb

from .connections import Database

SCHEMA_VERSION = 1
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"  # fixed width, so text order = time order

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id   TEXT PRIMARY KEY,
    body JSONB NOT NULL CHECK (jsonb_typeof(body) = 'object')
);
CREATE INDEX IF NOT EXISTS documents_by_owner ON documents ((body->>'owner'), (body->>'created_at'));
CREATE INDEX IF NOT EXISTS documents_by_status ON documents ((body->>'status'));
CREATE INDEX IF NOT EXISTS documents_by_expiry ON documents ((body->>'expires_at'));
CREATE INDEX IF NOT EXISTS documents_by_result_job ON documents ((body->>'result_job_id'));
CREATE INDEX IF NOT EXISTS documents_by_batch ON documents ((body->>'batch_id'));
CREATE TABLE IF NOT EXISTS batches (
    id   TEXT PRIMARY KEY,
    body JSONB NOT NULL CHECK (jsonb_typeof(body) = 'object')
);
CREATE INDEX IF NOT EXISTS batches_by_owner ON batches ((body->>'owner'), (body->>'created_at'));
CREATE TABLE IF NOT EXISTS exports (
    id   TEXT PRIMARY KEY,
    body JSONB NOT NULL CHECK (jsonb_typeof(body) = 'object')
);
CREATE INDEX IF NOT EXISTS exports_by_owner ON exports ((body->>'owner'), (body->>'created_at'));
CREATE INDEX IF NOT EXISTS exports_by_status ON exports ((body->>'status'), (body->>'created_at'));
CREATE INDEX IF NOT EXISTS exports_by_expiry ON exports ((body->>'expires_at'));
CREATE INDEX IF NOT EXISTS exports_by_job ON exports USING GIN ((body->'job_ids'));
-- The platform's own copy of each picture crop of a result (the OCR service forgets them after
-- OCR_JOB_TTL_SECONDS or a restart). Deleted with its document, however the document goes.
CREATE TABLE IF NOT EXISTS document_media (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    media_job   TEXT NOT NULL,
    filename    TEXT NOT NULL,
    data        BYTEA NOT NULL,
    PRIMARY KEY (document_id, media_job, filename)
);
CREATE TABLE IF NOT EXISTS platform_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# The fields listed for "My documents": everything except the (possibly large) result, the user's
# corrections and the key information (``field_request`` stays: the job poller needs it).
SUMMARY = "body - 'result' - 'corrections' - 'fields' - 'field_corrections'"
# An export without its list of documents (up to EXPORT_MAX_DOCUMENTS ids), for listings and progress.
EXPORT_SUMMARY = "body - 'job_ids'"
ACTIVE_EXPORT = "body->>'status' IN ('queued', 'running')"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def format_time(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def parse_time(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)


def json_safe(value: Any) -> Any:
    """PostgreSQL's JSONB cannot hold the NUL character (U+0000); OCR text very rarely contains
    one. Drop it from every string (keys too) so such a result can still be stored."""
    if isinstance(value, str):
        return value.replace("\x00", "") if "\x00" in value else value
    if isinstance(value, dict):
        return {json_safe(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_safe(v) for v in value]
    return value


class DocumentStore:
    def __init__(
        self,
        database: Database,
        *,
        retention_seconds: float,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.database = database
        self.retention_seconds = retention_seconds
        self._clock = clock

    # ── set-up ────────────────────────────────────────────────────────────────

    def prepare(self) -> None:
        """Create the tables and indexes (once, at startup; safe to repeat)."""
        self.database.prepare(SCHEMA)
        self.database.execute(
            "INSERT INTO platform_meta (key, value) VALUES ('documents_schema_version', %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (str(SCHEMA_VERSION),),
        )

    def now(self) -> datetime:
        return self._clock()

    # ── low-level helpers (run in a worker thread) ───────────────────────────

    def _read(self, query: str, params: tuple = ()) -> list[dict]:
        return self.database.execute(query, params)

    def _write(self, query: str, params: tuple = ()) -> int:
        def work(cursor) -> int:
            cursor.execute(query, params)
            return cursor.rowcount

        return self.database.run(work)

    async def _run(self, function: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(function, *args)

    def _stamp(self) -> str:
        return format_time(self._clock())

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
        await self._run(self._write, "INSERT INTO documents (id, body) VALUES (%s, %s)", (job["id"], Jsonb(json_safe(job))))

    async def get_job(self, job_id: str, *, owner: str | None = None) -> dict | None:
        """A live job (not expired), or None. With ``owner``, only that user's job."""
        query = "SELECT body FROM documents WHERE id = %s AND body->>'expires_at' > %s"
        params: tuple = (job_id, self._stamp())
        if owner is not None:
            query += " AND body->>'owner' = %s"
            params += (owner,)
        rows = await self._run(self._read, query, params)
        return rows[0]["body"] if rows else None

    async def find_by_result_job(self, result_job_id: str, *, owner: str) -> dict | None:
        """The user's live job whose OCR result carries this job id (pictures use it)."""
        rows = await self._run(
            self._read,
            f"SELECT {SUMMARY} AS body FROM documents WHERE body->>'result_job_id' = %s "
            "AND body->>'owner' = %s AND body->>'expires_at' > %s LIMIT 1",
            (result_job_id, owner, self._stamp()),
        )
        return rows[0]["body"] if rows else None

    # ── picture crops ─────────────────────────────────────────────────────────

    async def save_media(self, document_id: str, media_job: str, filename: str, data: bytes) -> None:
        """Keep a copy of one picture crop (a second copy of the same picture is ignored)."""
        await self._run(
            self._write,
            "INSERT INTO document_media (document_id, media_job, filename, data) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (document_id, media_job, filename, data),
        )

    async def get_media(self, document_id: str, media_job: str, filename: str) -> bytes | None:
        rows = await self._run(
            self._read,
            "SELECT data FROM document_media WHERE document_id = %s AND media_job = %s AND filename = %s",
            (document_id, media_job, filename),
        )
        return bytes(rows[0]["data"]) if rows else None

    async def list_jobs(self, owner: str) -> list[dict]:
        """The user's live jobs, newest first, without results (for "My documents")."""
        rows = await self._run(
            self._read,
            f"SELECT {SUMMARY} AS body FROM documents WHERE body->>'owner' = %s "
            "AND body->>'expires_at' > %s ORDER BY body->>'created_at' DESC, id DESC",
            (owner, self._stamp()),
        )
        return [row["body"] for row in rows]

    async def processing_jobs(self) -> list[dict]:
        """Jobs still waiting for the OCR service (the background poller checks these)."""
        rows = await self._run(
            self._read, f"SELECT {SUMMARY} AS body FROM documents WHERE body->>'status' = 'processing'"
        )
        return [row["body"] for row in rows]

    async def fail_interrupted(self) -> int:
        """At startup: fail jobs a previous run left mid-request. A job without a service job id was a
        synchronous OCR request inside the old process, which cannot finish any more. (Jobs with a
        service job id are still checked by the poller: the OCR service may have finished them.)
        Assumes one backend process per database (the process lock makes sure)."""
        changes = {
            "status": "failed",
            "error": {"code": "job_not_submitted", "detail": "interrupted by a restart"},
            "updated_at": self._stamp(),
        }
        return await self._run(
            self._write,
            "UPDATE documents SET body = body || %s WHERE body->>'status' = 'processing' "
            "AND body->>'service_job_id' IS NULL",
            (Jsonb(changes),),
        )

    async def set_service_job(self, job_id: str, service_job_id: str) -> None:
        await self._run(
            self._write,
            "UPDATE documents SET body = body || %s WHERE id = %s",
            (Jsonb({"service_job_id": service_job_id, "updated_at": self._stamp()}), job_id),
        )

    async def complete_job(
        self, job_id: str, *, result: dict, result_job_id: str | None, extra: dict | None = None
    ) -> bool:
        """Store the result. Only a job still processing can complete (first writer wins). ``extra``
        top-level fields are stored in the same write (the key information found in the result)."""
        now = self._stamp()
        changes = {
            **(json_safe(extra) if extra else {}),
            "status": "done",
            "result": json_safe(result),
            "result_job_id": result_job_id,
            "completed_at": now,
            "updated_at": now,
        }
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = body || %s WHERE id = %s AND body->>'status' = 'processing'",
            (Jsonb(changes), job_id),
        )
        return changed > 0

    async def fail_job(self, job_id: str, code: str, *, detail: str | None = None, status: int | None = None) -> bool:
        """Mark a processing job failed. A finished job is never turned into a failure. ``status`` is
        the HTTP status the user gets when they ask for it (e.g. 504 after a timeout)."""
        error = {"code": code, "detail": detail, **({"status": status} if status else {})}
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = body || %s WHERE id = %s AND body->>'status' = 'processing'",
            (Jsonb(json_safe({"status": "failed", "error": error, "updated_at": self._stamp()})), job_id),
        )
        return changed > 0

    async def save_corrections(self, job_id: str, *, owner: str, corrections: dict[str, str]) -> bool:
        """Replace the user's corrections of a finished job (one field, one atomic write)."""
        now = self._stamp()
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = body || %s WHERE id = %s AND body->>'owner' = %s "
            "AND body->>'status' = 'done' AND body->>'expires_at' > %s",
            (Jsonb(json_safe({"corrections": corrections, "updated_at": now})), job_id, owner, now),
        )
        return changed > 0

    async def save_fields(self, job_id: str, *, owner: str, changes: dict) -> bool:
        """Merge key-information changes (``fields``, ``field_request``, ``field_corrections``) into a
        finished job of this owner, in one atomic write. False if there is no such job."""
        allowed = {"fields", "field_request", "field_corrections"}
        if not changes or not set(changes) <= allowed:
            raise ValueError("only key-information fields can be saved here")
        now = self._stamp()
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = body || %s WHERE id = %s AND body->>'owner' = %s "
            "AND body->>'status' = 'done' AND body->>'expires_at' > %s",
            (Jsonb(json_safe({**changes, "updated_at": now})), job_id, owner, now),
        )
        return changed > 0

    async def save_field_corrections(self, job_id: str, *, owner: str, corrections: dict) -> bool:
        """Replace the user's field corrections of a finished job that has key information."""
        now = self._stamp()
        changed = await self._run(
            self._write,
            "UPDATE documents SET body = body || %s WHERE id = %s AND body->>'owner' = %s "
            "AND body->>'status' = 'done' AND body->>'expires_at' > %s AND jsonb_typeof(body->'fields') = 'object'",
            (Jsonb(json_safe({"field_corrections": corrections, "updated_at": now})), job_id, owner, now),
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
        await self._run(self._write, "INSERT INTO batches (id, body) VALUES (%s, %s)", (batch["id"], Jsonb(batch)))

    async def get_batch(self, batch_id: str, *, owner: str) -> dict | None:
        """The user's batch, or None (unknown, expired, deleted or someone else's)."""
        rows = await self._run(
            self._read,
            "SELECT body FROM batches WHERE id = %s AND body->>'owner' = %s AND body->>'expires_at' > %s",
            (batch_id, owner, self._stamp()),
        )
        return rows[0]["body"] if rows else None

    async def list_batches(self, owner: str) -> list[dict]:
        """The user's live batches, newest first."""
        rows = await self._run(
            self._read,
            "SELECT body FROM batches WHERE body->>'owner' = %s AND body->>'expires_at' > %s "
            "ORDER BY body->>'created_at' DESC, id DESC",
            (owner, self._stamp()),
        )
        return [row["body"] for row in rows]

    async def batch_jobs(self, batch_id: str, *, owner: str) -> list[dict]:
        """The batch's live documents, in upload order, without results."""
        rows = await self._run(
            self._read,
            f"SELECT {SUMMARY} AS body FROM documents WHERE body->>'batch_id' = %s "
            "AND body->>'owner' = %s AND body->>'expires_at' > %s ORDER BY body->>'created_at', id",
            (batch_id, owner, self._stamp()),
        )
        return [row["body"] for row in rows]

    async def finish_batch_uploads(self, batch_id: str, *, owner: str) -> dict | None:
        changed = await self._run(
            self._write,
            "UPDATE batches SET body = body || '{\"uploads_finished\": true}'::jsonb "
            "WHERE id = %s AND body->>'owner' = %s",
            (batch_id, owner),
        )
        return await self.get_batch(batch_id, owner=owner) if changed else None

    async def delete_batch(self, batch_id: str, *, owner: str) -> list[dict] | None:
        """Delete the user's batch and all its documents now. Returns the deleted documents (for
        their files and page refunds), or None if there was no such batch."""

        def work(cursor) -> list[dict] | None:
            cursor.execute("DELETE FROM batches WHERE id = %s AND body->>'owner' = %s RETURNING id", (batch_id, owner))
            if cursor.fetchone() is None:
                return None
            cursor.execute(
                f"DELETE FROM documents WHERE body->>'batch_id' = %s AND body->>'owner' = %s RETURNING {SUMMARY} AS body",
                (batch_id, owner),
            )
            return [row["body"] for row in cursor.fetchall()]

        # The owner's lock: an upload into this batch (accounts.reserve) waits until it is gone.
        return await self._run(lambda: self.database.run(work, lock=f"owner:{owner}"))

    async def clear_batches(self, batch_ids: list[str], *, owner: str) -> int:
        """Remove the user's batches from their batch list, keeping every document: the documents
        stay in "My documents" as single documents (their batch_id is cleared). Returns how many
        batches were removed."""
        if not batch_ids:
            return 0

        def work(cursor) -> int:
            cursor.execute(
                "DELETE FROM batches WHERE id = ANY(%s) AND body->>'owner' = %s RETURNING id", (batch_ids, owner)
            )
            removed = [row["id"] for row in cursor.fetchall()]
            if removed:
                cursor.execute(
                    "UPDATE documents SET body = jsonb_set(body, '{batch_id}', 'null'::jsonb) "
                    "WHERE body->>'batch_id' = ANY(%s) AND body->>'owner' = %s",
                    (removed, owner),
                )
            return len(removed)

        # The owner's lock, as for delete_batch: no upload can join a batch while it is removed.
        return await self._run(lambda: self.database.run(work, lock=f"owner:{owner}"))

    # ── deletion ──────────────────────────────────────────────────────────────

    async def delete_job(self, job_id: str, *, owner: str) -> dict | None:
        """Delete the user's job now. Returns what was deleted (so its file can be removed)."""
        rows = await self._run(
            self._read,
            f"DELETE FROM documents WHERE id = %s AND body->>'owner' = %s RETURNING {SUMMARY} AS body",
            (job_id, owner),
        )
        return rows[0]["body"] if rows else None

    async def take_expired(self) -> list[dict]:
        """Delete every expired job that is no longer processing; returns them (for their files)."""
        now = self._stamp()

        def work(cursor) -> list[dict]:
            cursor.execute(
                f"DELETE FROM documents WHERE body->>'expires_at' <= %s AND body->>'status' != 'processing' "
                f"RETURNING {SUMMARY} AS body",
                (now,),
            )
            rows = [row["body"] for row in cursor.fetchall()]
            # A batch goes once it has expired and none of its documents is left.
            cursor.execute(
                "DELETE FROM batches b WHERE b.body->>'expires_at' <= %s AND NOT EXISTS "
                "(SELECT 1 FROM documents d WHERE d.body->>'batch_id' = b.id)",
                (now,),
            )
            return rows

        return await self._run(self.database.run, work)

    async def stored_paths(self) -> set[str]:
        """Every file location still referenced by a job (orphan clean-up keeps these)."""
        rows = await self._run(
            self._read,
            "SELECT body->'file'->>'stored_as' AS path FROM documents WHERE body->'file'->>'stored_as' IS NOT NULL",
        )
        return {row["path"] for row in rows}

    async def compact(self) -> str:
        """VACUUM the document tables after deletions, so the space of deleted results is reused
        (PostgreSQL keeps deleted rows on disk until a vacuum; autovacuum would get there later)."""
        try:
            await self._run(self.database.vacuum, "documents", "batches")
            return "ok"
        except Exception:  # noqa: BLE001 (a busy table is fine: autovacuum will do it)
            return "busy"

    # ── exports (background ZIPs: services/export_worker.py) ─────────────────
    #
    # An export's ``body``: owner, status (queued -> running -> done | failed), format, the documents
    # it contains (``job_ids``), progress counts and timestamps. The ZIP itself is a file on disk
    # (storage/export_files.py), named after the export id. It expires with the earliest-expiring
    # document it contains, and is deleted with any of them.

    def new_export(
        self, export_id: str, *, owner: str, user_id: str, fmt: str, job_ids: list[str], batch_id: str | None,
        expires_at: str, language: str = "en", style: str = "professional", repeats: str = "leave_out",
    ) -> dict:
        now = self._stamp()
        return {
            "v": SCHEMA_VERSION,
            "id": export_id,
            "owner": owner,
            "user_id": user_id,
            "status": "queued",
            "format": fmt,
            "language": language,
            "style": style,
            "repeats": repeats,
            "batch_id": batch_id,
            "job_ids": job_ids,
            "total": len(job_ids),
            "completed": 0,
            "failed": 0,
            "skipped": 0,
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "finished_at": None,
            "expires_at": expires_at,
            "error_code": None,
        }

    async def export_candidates(self, job_ids: list[str], *, owner: str) -> list[dict]:
        """The user's live jobs among ``job_ids`` (id, status, expires_at and batch_id only)."""
        return await self._run(
            self._read,
            "SELECT id, body->>'status' AS status, body->>'expires_at' AS expires_at, "
            "body->>'batch_id' AS batch_id FROM documents "
            "WHERE id = ANY(%s) AND body->>'owner' = %s AND body->>'expires_at' > %s",
            (job_ids, owner, self._stamp()),
        )

    async def create_export(self, export: dict, *, max_active: int) -> int | None:
        """Store a queued export, unless its owner already has ``max_active`` exports queued or
        running: then nothing is stored and that number is returned (None when stored)."""
        now = self._stamp()

        def work(cursor) -> int | None:
            cursor.execute(
                f"SELECT count(*) AS n FROM exports WHERE body->>'owner' = %s AND {ACTIVE_EXPORT} "
                "AND body->>'expires_at' > %s",
                (export["owner"], now),
            )
            active = cursor.fetchone()["n"]
            if active >= max_active:
                return active
            cursor.execute("INSERT INTO exports (id, body) VALUES (%s, %s)", (export["id"], Jsonb(export)))
            return None

        return await self._run(lambda: self.database.run(work, lock=f"exports:{export['owner']}"))

    async def get_export(self, export_id: str, *, owner: str) -> dict | None:
        """The user's live export (without its document list), or None."""
        rows = await self._run(
            self._read,
            f"SELECT {EXPORT_SUMMARY} AS body FROM exports WHERE id = %s AND body->>'owner' = %s "
            "AND body->>'expires_at' > %s",
            (export_id, owner, self._stamp()),
        )
        return rows[0]["body"] if rows else None

    async def list_exports(self, owner: str, *, batch_id: str | None = None) -> list[dict]:
        """The user's live exports, newest first (without their document lists)."""
        query = (
            f"SELECT {EXPORT_SUMMARY} AS body FROM exports WHERE body->>'owner' = %s AND body->>'expires_at' > %s"
        )
        params: tuple = (owner, self._stamp())
        if batch_id is not None:
            query += " AND body->>'batch_id' = %s"
            params += (batch_id,)
        rows = await self._run(self._read, query + " ORDER BY body->>'created_at' DESC, id DESC", params)
        return [row["body"] for row in rows]

    async def claim_next_export(self) -> dict | None:
        """The oldest queued export, now ``running`` (the whole body, document list included)."""
        now = self._stamp()

        def work(cursor) -> dict | None:
            cursor.execute(
                "SELECT id FROM exports WHERE body->>'status' = 'queued' AND body->>'expires_at' > %s "
                "ORDER BY body->>'created_at', id LIMIT 1",
                (now,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            cursor.execute(
                "UPDATE exports SET body = body || %s WHERE id = %s AND body->>'status' = 'queued' RETURNING body",
                (Jsonb({"status": "running", "started_at": now, "updated_at": now}), row["id"]),
            )
            claimed = cursor.fetchone()
            return claimed["body"] if claimed else None

        return await self._run(lambda: self.database.run(work, lock="exports-worker"))

    async def update_running_export(self, export_id: str, changes: dict) -> bool:
        """Merge ``changes`` into a running export. False if it is no longer running (deleted,
        expired or reset), so the worker can stop."""
        changed = await self._run(
            self._write,
            "UPDATE exports SET body = body || %s WHERE id = %s AND body->>'status' = 'running' "
            "AND body->>'expires_at' > %s",
            (Jsonb(json_safe({**changes, "updated_at": self._stamp()})), export_id, self._stamp()),
        )
        return changed > 0

    async def delete_export(self, export_id: str, *, owner: str) -> bool:
        rows = await self._run(
            self._read, "DELETE FROM exports WHERE id = %s AND body->>'owner' = %s RETURNING id", (export_id, owner)
        )
        return bool(rows)

    async def delete_exports_with_jobs(self, job_ids: list[str], *, owner: str | None = None) -> list[str]:
        """Delete every export that contains one of these documents; returns their ids (for their files)."""
        if not job_ids:
            return []
        query = "DELETE FROM exports WHERE body->'job_ids' ?| %s"
        params: tuple = (list(job_ids),)
        if owner is not None:
            query += " AND body->>'owner' = %s"
            params += (owner,)
        rows = await self._run(self._read, query + " RETURNING id", params)
        return [row["id"] for row in rows]

    async def take_expired_exports(self) -> list[str]:
        """Delete every expired export; returns their ids (for their files)."""
        rows = await self._run(
            self._read, "DELETE FROM exports WHERE body->>'expires_at' <= %s RETURNING id", (self._stamp(),)
        )
        return [row["id"] for row in rows]

    async def export_states(self) -> dict[str, str]:
        """Every export id and its status (orphan clean-up keeps the files of these)."""
        rows = await self._run(self._read, "SELECT id, body->>'status' AS status FROM exports")
        return {row["id"]: row["status"] for row in rows}

    async def requeue_running_exports(self) -> list[str]:
        """At startup: exports a previous run was building go back to the queue (from the start)."""
        changes = {"status": "queued", "completed": 0, "failed": 0, "skipped": 0, "started_at": None,
                   "updated_at": self._stamp()}
        rows = await self._run(
            self._read,
            "UPDATE exports SET body = body || %s WHERE body->>'status' = 'running' RETURNING id",
            (Jsonb(changes),),
        )
        return [row["id"] for row in rows]
