"""The AI tool worker: runs queued AI tasks in the background, in this process.

``POST /api/ocr/jobs/{job_id}/ai`` stores a ``queued`` task (storage/ai_tasks.py) and calls
``notify``. This worker (one asyncio task, started at startup like the ZIP export worker) claims
queued tasks oldest first, at most AI_CONCURRENCY at once, and runs each one:

1. load the job (its owner's only) and its reviewed text (corrections applied); the job itself is
   never changed. The ``compare`` tool also loads ``params.other`` (the same owner's, finished); if
   either document is gone the task is abandoned;
2. run the tool (services/ai_tools/tools.py); progress (model requests done / planned) is stored
   after every request, and a task that was deleted or expired meanwhile stops there;
3. store the validated result, the model name and the pages that were sent; or fail the task with
   the model error's code (``assistant_timeout``, ``assistant_unreachable``,
   ``assistant_invalid_response``, ``assistant_model_missing`` ...) or ``document_too_long``.

A shutdown cancels running tasks; ``recover`` at the next startup puts them back in the queue (a
task interrupted twice fails with ``interrupted``, so a task that crashes the process cannot loop).

Logs carry task and job ids, the tool, counts, durations and error codes only: never document text,
questions, prompts or replies.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import AsyncIterator

from ...config import Settings
from ...storage.ai_tasks import AiTaskStore
from ...storage.documents import DocumentStore, format_time
from ..llm.base import LlmClient, LlmError
from .text import document_pages
from .tools import RUNNERS, DocumentTooLong, RunContext, check_length

log = logging.getLogger(__name__)

MAX_RUNS = 2  # a task interrupted this many times by a restart fails with "interrupted"


class _Abandoned(Exception):
    """The task was deleted or expired while it ran."""


class _Runner:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.wake = asyncio.Event()
        self.runs: set[asyncio.Task] = set()


class AiWorker:
    def __init__(
        self, tasks: AiTaskStore, store: DocumentStore, llm: Callable[[], LlmClient | None], settings: Settings
    ) -> None:
        self.tasks = tasks
        self.store = store
        self._llm = llm  # read when a task runs (the app's current client)
        self.settings = settings
        self._runners: list[_Runner] = []

    # ── lifecycle ────────────────────────────────────────────────────────────

    async def recover(self) -> int:
        """At startup: tasks the previous run was working on go back to the queue."""
        requeued = await self.tasks.requeue_running()
        if requeued:
            log.info("interrupted ai tasks requeued", extra={"count": len(requeued)})
        return len(requeued)

    def notify(self) -> None:
        """A new task was queued: look for work now. Thread-safe."""
        for runner in list(self._runners):
            runner.loop.call_soon_threadsafe(runner.wake.set)

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        runner = _Runner()
        self._runners.append(runner)
        loop_task = asyncio.create_task(self._loop(runner))
        try:
            yield
        finally:
            self._runners.remove(runner)
            loop_task.cancel()
            await asyncio.gather(loop_task, return_exceptions=True)
            for run in list(runner.runs):
                run.cancel()
            await asyncio.gather(*runner.runs, return_exceptions=True)

    async def _loop(self, runner: _Runner) -> None:
        log.info("ai worker started", extra={"concurrency": self.settings.ai_concurrency})
        while True:
            runner.wake.clear()
            try:
                while len(runner.runs) < self.settings.ai_concurrency:
                    task = await self.tasks.claim_next()
                    if task is None:
                        break
                    run = asyncio.create_task(self.run(task))
                    runner.runs.add(run)
                    run.add_done_callback(lambda t, r=runner: (r.runs.discard(t), r.wake.set()))
            except asyncio.CancelledError:
                raise
            except Exception:  # keep going after a bad round (e.g. the database was busy)
                log.exception("ai task claim failed")
            try:
                await asyncio.wait_for(runner.wake.wait(), timeout=self.settings.dispatch_interval_seconds)
            except TimeoutError:
                pass

    # ── one task ─────────────────────────────────────────────────────────────

    async def run(self, task: dict) -> str:
        """Run one claimed (``running``) task. Returns its final status: done, failed or abandoned."""
        task_id, tool = task["id"], task["tool"]
        started = time.monotonic()
        runs = int(task.get("runs") or 0) + 1
        try:
            if not await self.tasks.update_running(task_id, {"runs": runs}):
                raise _Abandoned
            if runs > MAX_RUNS:
                return await self._fail(task, "interrupted", started)
            job = await self.store.get_job(task["job_id"], owner=task["owner"])
            if job is None:
                raise _Abandoned  # the job was deleted: its tasks go with it
            if job.get("status") != "done" or not job.get("result"):
                return await self._fail(task, "job_not_done", started)
            other = None
            if tool == "compare":
                other_id = (task.get("params") or {}).get("other")
                other = await self.store.get_job(other_id, owner=task["owner"]) if other_id else None
                if other is None:
                    raise _Abandoned  # the other document was deleted or expired: the task goes with it
                if other.get("status") != "done" or not other.get("result"):
                    return await self._fail(task, "job_not_done", started)
            llm = self._llm()
            if llm is None:
                return await self._fail(task, "assistant_disabled", started)
            pages = await asyncio.to_thread(document_pages, job)
            check_length(tool, task.get("params") or {}, job, pages, self.settings)

            async def report(progress: dict) -> None:
                if not await self.tasks.update_running(task_id, {"progress": progress}):
                    raise _Abandoned

            context = RunContext(
                task=task, job=job, llm=llm, settings=self.settings, pages=pages, report=report, other=other
            )
            result, pages_used = await RUNNERS[tool](context)
            finished = await self.tasks.update_running(
                task_id,
                {
                    "status": "done",
                    "result": result,
                    "model": llm.model,
                    "pages_used": pages_used,
                    "progress": {"done": context.done, "total": context.done},
                    "finished_at": format_time(self.store.now()),
                },
            )
            if not finished:
                raise _Abandoned
            log.info(
                "ai task finished",
                extra={"task_id": task_id, "job_id": task["job_id"], "tool": tool, "requests": context.done,
                       "pages": len(pages_used), "seconds": round(time.monotonic() - started, 2)},
            )
            return "done"
        except _Abandoned:
            log.info("ai task abandoned (deleted or expired)", extra={"task_id": task_id, "tool": tool})
            return "abandoned"
        except DocumentTooLong:
            return await self._fail(task, "document_too_long", started)
        except LlmError as error:
            return await self._fail(task, error.code, started)
        except asyncio.CancelledError:
            raise  # shutdown: requeued at the next startup
        except Exception as error:  # noqa: BLE001
            log.error("ai task failed", extra={"task_id": task_id, "tool": tool, "error": type(error).__name__})
            return await self._fail(task, "assistant_failed", started)

    async def _fail(self, task: dict, code: str, started: float) -> str:
        await self.tasks.update_running(
            task["id"], {"status": "failed", "error_code": code, "finished_at": format_time(self.store.now())}
        )
        log.info(
            "ai task failed",
            extra={"task_id": task["id"], "job_id": task["job_id"], "tool": task["tool"], "code": code,
                   "seconds": round(time.monotonic() - started, 2)},
        )
        return "failed"
