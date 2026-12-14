"""AI document tool tasks: one JSON object per task in PostgreSQL, like the ZIP exports.

    ai_tasks(id TEXT PRIMARY KEY, body JSONB NOT NULL)

A task's ``body`` (``new_task``): owner, the job it reads, the tool and its parameters, status
(queued -> running -> done | failed), progress (model requests done / planned), the validated
result, an error code, the model name and the pages that were sent. The task never holds a copy of
the document; it reads the job's reviewed text when it runs.

A task expires with its job (``expires_at`` is the job's; a ``compare`` task's is the earlier of
its two documents') and is deleted with it: job and batch DELETE call ``delete_for_jobs``; the
retention sweeper calls ``take_expired`` (which also removes tasks whose job is gone). A compare
task is deleted with either document (``params.other`` too), so it never keeps text from a
deleted document. At startup ``requeue_running`` puts tasks the previous run was working on
back in the queue (they start again from the beginning).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from .connections import Database
from .documents import format_time, json_safe, utcnow

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_tasks (
    id   TEXT PRIMARY KEY,
    body JSONB NOT NULL CHECK (jsonb_typeof(body) = 'object')
);
CREATE INDEX IF NOT EXISTS ai_tasks_by_job ON ai_tasks ((body->>'job_id'));
CREATE INDEX IF NOT EXISTS ai_tasks_by_owner ON ai_tasks ((body->>'owner'));
CREATE INDEX IF NOT EXISTS ai_tasks_by_status ON ai_tasks ((body->>'status'), (body->>'created_at'));
"""

ACTIVE = "body->>'status' IN ('queued', 'running')"
# A compare task also reads its other document (params.other): it goes with either of them.
OTHER = "(body->>'tool' = 'compare' AND body->'params'->>'other' = ANY(%s))"


class AiTaskStore:
    def __init__(self, database: Database, *, clock: Callable[[], datetime] = utcnow) -> None:
        self.database = database
        self._clock = clock

    def prepare(self) -> None:
        """Create the table and indexes (once, at startup; safe to repeat)."""
        self.database.prepare(SCHEMA)

    def _stamp(self) -> str:
        return format_time(self._clock())

    async def _run(self, function: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(function, *args)

    def _read(self, query: str, params: tuple = ()) -> list[dict]:
        return self.database.execute(query, params)

    # ── creating and reading ─────────────────────────────────────────────────

    def new_task(
        self, task_id: str, *, job_id: str, owner: str, user_id: str, tool: str, language: str, params: dict,
        expires_at: str,
    ) -> dict:
        now = self._stamp()
        return {
            "v": SCHEMA_VERSION,
            "id": task_id,
            "job_id": job_id,
            "owner": owner,
            "user_id": user_id,
            "tool": tool,
            "status": "queued",
            "language": language,
            "params": params,
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "finished_at": None,
            "expires_at": expires_at,
            "progress": {"done": 0, "total": 0},
            "result": None,
            "error_code": None,
            "model": None,
            "pages_used": [],
        }

    async def create(self, task: dict, *, max_active: int) -> int | None:
        """Store a queued task, unless its owner already has ``max_active`` tasks queued or running:
        then nothing is stored and that number is returned (None when stored)."""
        now = self._stamp()

        def work(cursor) -> int | None:  # noqa: ANN001
            cursor.execute(
                f"SELECT count(*) AS n FROM ai_tasks WHERE body->>'owner' = %s AND {ACTIVE} AND body->>'expires_at' > %s",
                (task["owner"], now),
            )
            active = cursor.fetchone()["n"]
            if active >= max_active:
                return active
            cursor.execute("INSERT INTO ai_tasks (id, body) VALUES (%s, %s)", (task["id"], Jsonb(json_safe(task))))
            return None

        return await self._run(lambda: self.database.run(work, lock=f"ai-tasks:{task['owner']}"))

    async def get(self, task_id: str, *, owner: str, job_id: str) -> dict | None:
        rows = await self._run(
            self._read,
            "SELECT body FROM ai_tasks WHERE id = %s AND body->>'owner' = %s AND body->>'job_id' = %s "
            "AND body->>'expires_at' > %s",
            (task_id, owner, job_id, self._stamp()),
        )
        return rows[0]["body"] if rows else None

    async def list_for_job(self, job_id: str, *, owner: str) -> list[dict]:
        """The job's live tasks, newest first."""
        rows = await self._run(
            self._read,
            "SELECT body FROM ai_tasks WHERE body->>'job_id' = %s AND body->>'owner' = %s AND body->>'expires_at' > %s "
            "ORDER BY body->>'created_at' DESC, id DESC",
            (job_id, owner, self._stamp()),
        )
        return [row["body"] for row in rows]

    # ── the worker ────────────────────────────────────────────────────────────

    async def claim_next(self) -> dict | None:
        """The oldest queued task, now ``running``."""
        now = self._stamp()

        def work(cursor) -> dict | None:  # noqa: ANN001
            cursor.execute(
                "SELECT id FROM ai_tasks WHERE body->>'status' = 'queued' AND body->>'expires_at' > %s "
                "ORDER BY body->>'created_at', id LIMIT 1",
                (now,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            cursor.execute(
                "UPDATE ai_tasks SET body = body || %s WHERE id = %s AND body->>'status' = 'queued' RETURNING body",
                (Jsonb({"status": "running", "started_at": now, "updated_at": now}), row["id"]),
            )
            claimed = cursor.fetchone()
            return claimed["body"] if claimed else None

        return await self._run(lambda: self.database.run(work, lock="ai-tasks-worker"))

    async def update_running(self, task_id: str, changes: dict) -> bool:
        """Merge ``changes`` into a running task. False if it is no longer running (deleted, expired
        or reset), so the worker can stop."""
        now = self._stamp()
        rows = await self._run(
            self._read,
            "UPDATE ai_tasks SET body = body || %s WHERE id = %s AND body->>'status' = 'running' "
            "AND body->>'expires_at' > %s RETURNING id",
            (Jsonb(json_safe({**changes, "updated_at": now})), task_id, now),
        )
        return bool(rows)

    async def requeue_running(self) -> list[str]:
        """At startup: tasks a previous run was working on go back to the queue (from the start)."""
        changes = {"status": "queued", "started_at": None, "progress": {"done": 0, "total": 0},
                   "updated_at": self._stamp()}
        rows = await self._run(
            self._read,
            "UPDATE ai_tasks SET body = body || %s WHERE body->>'status' = 'running' RETURNING id",
            (Jsonb(changes),),
        )
        return [row["id"] for row in rows]

    # ── suggestions (review and fields tools) ─────────────────────────────────

    async def set_suggestion_status(
        self, task_id: str, *, owner: str, job_id: str, suggestion_id: str, status: str
    ) -> dict | None | bool:
        """Set one suggestion's status. Returns the updated task, None if there is no such task, or
        False if the task has no suggestion with this id."""
        now = self._stamp()

        def work(cursor) -> dict | None | bool:  # noqa: ANN001
            cursor.execute(
                "SELECT body FROM ai_tasks WHERE id = %s AND body->>'owner' = %s AND body->>'job_id' = %s "
                "AND body->>'expires_at' > %s FOR UPDATE",
                (task_id, owner, job_id, now),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            body = row["body"]
            suggestions = ((body.get("result") or {}).get("suggestions")) or []
            match = next((s for s in suggestions if isinstance(s, dict) and s.get("id") == suggestion_id), None)
            if match is None:
                return False
            match["status"] = status
            body["updated_at"] = now
            cursor.execute(
                "UPDATE ai_tasks SET body = body || %s WHERE id = %s",
                (Jsonb(json_safe({"result": body["result"], "updated_at": now})), task_id),
            )
            return body

        return await self._run(lambda: self.database.run(work))

    # ── deletion ──────────────────────────────────────────────────────────────

    async def delete(self, task_id: str, *, owner: str, job_id: str) -> bool:
        rows = await self._run(
            self._read,
            "DELETE FROM ai_tasks WHERE id = %s AND body->>'owner' = %s AND body->>'job_id' = %s RETURNING id",
            (task_id, owner, job_id),
        )
        return bool(rows)

    async def delete_for_jobs(self, job_ids: list[str], *, owner: str | None = None) -> int:
        """Delete every task of these jobs (the job was deleted), and every compare task whose other
        document is one of them. Returns how many."""
        if not job_ids:
            return 0
        query = f"DELETE FROM ai_tasks WHERE (body->>'job_id' = ANY(%s) OR {OTHER})"
        params: tuple = (list(job_ids), list(job_ids))
        if owner is not None:
            query += " AND body->>'owner' = %s"
            params += (owner,)
        return len(await self._run(self._read, query + " RETURNING id", params))

    async def take_expired(self) -> int:
        """Delete expired tasks and tasks whose job (or, for compare, other document) no longer
        exists. Returns how many."""
        rows = await self._run(
            self._read,
            "DELETE FROM ai_tasks t WHERE t.body->>'expires_at' <= %s "
            "OR NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = t.body->>'job_id') "
            "OR (t.body->>'tool' = 'compare' AND NOT EXISTS "
            "(SELECT 1 FROM documents d WHERE d.id = t.body->'params'->>'other')) RETURNING t.id",
            (self._stamp(),),
        )
        return len(rows)
