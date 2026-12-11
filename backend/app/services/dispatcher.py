"""The job dispatcher: starts queued documents when there is room, a few at a time.

Uploads never call the OCR service themselves: they store a ``queued`` job and call ``notify``. The
dispatcher (one asyncio task inside the single API process, started at startup) then repeatedly
claims the next job that may start (``AccountStore.claim_next``: oldest first, skipping users who
already run MAX_CONCURRENT_JOBS_PER_USER documents, nothing while OCR_MAX_ACTIVE_JOBS_GLOBAL run in
total) and runs it as its own task (``document_processing.run_job``). When a run ends its slot is
settled and the dispatcher looks again, so the next queued document starts automatically.

Why this is safe without Redis or Celery: every state change is one PostgreSQL transaction (claim,
complete, fail, release; claiming holds the ``dispatcher`` advisory lock), the queue *is* the
documents table, and the platform runs as one process (``ProcessLock``), so nothing can be claimed
twice. After a restart, queued jobs simply start again;
a job that was being sent when the process died is failed, never re-sent blindly
(``DocumentStore.fail_interrupted``): the user can retry it, which reuses its page charge.

At a normal shutdown, documents being sent get DISPATCHER_SHUTDOWN_GRACE_SECONDS to finish; only
a crash (or a very slow OCR call) leaves interrupted jobs behind.

The dispatcher also wakes up every ``DISPATCH_INTERVAL_SECONDS`` on its own, so a slot freed by the
job poller (a long document finished at the service) is noticed without a notification.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from ..config import Settings
from ..storage.accounts import AccountStore
from ..storage.connections import Database
from ..storage.documents import DocumentStore
from ..storage.files import FileStore
from .document_processing import run_job

if sys.platform == "win32":  # development on Windows; the server is Linux
    import msvcrt

    def _lock_file(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # OSError if another process holds it

    def _unlock_file(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock_file(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # OSError if another process holds it

    def _unlock_file(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
from .limits import limits_from
from .ocr_client import OcrClient

log = logging.getLogger(__name__)


class _Runner:
    """One running dispatch loop (one per event loop; production has exactly one)."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.wake = asyncio.Event()
        self.runs: set[asyncio.Task] = set()


class Dispatcher:
    def __init__(
        self, client: OcrClient, store: DocumentStore, accounts: AccountStore, files: FileStore, settings: Settings
    ) -> None:
        self.client = client
        self.store = store
        self.accounts = accounts
        self.files = files
        self.settings = settings
        self._runners: list[_Runner] = []

    def notify(self) -> None:
        """Something changed (a job was queued, retried or ended): look for work now. Thread-safe."""
        for runner in list(self._runners):
            runner.loop.call_soon_threadsafe(runner.wake.set)

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Run the dispatch loop for as long as the context is open (the app's lifespan)."""
        runner = _Runner()
        self._runners.append(runner)
        loop_task = asyncio.create_task(self._loop(runner))
        try:
            yield
        finally:
            self._runners.remove(runner)
            loop_task.cancel()  # start nothing new
            await asyncio.gather(loop_task, return_exceptions=True)
            # Documents being sent may finish within the grace period; the rest are cut off and left
            # "processing": the next startup fails them (never re-sent blindly).
            if runner.runs:
                await asyncio.wait(list(runner.runs), timeout=self.settings.dispatcher_shutdown_grace_seconds)
            for run in list(runner.runs):
                run.cancel()
            await asyncio.gather(*runner.runs, return_exceptions=True)

    async def _loop(self, runner: _Runner) -> None:
        log.info("dispatcher started", extra={"global_limit": self.settings.ocr_max_active_jobs_global})
        while True:
            runner.wake.clear()
            try:
                await self.dispatch_ready(runner)
            except asyncio.CancelledError:
                raise
            except Exception:  # keep dispatching after a bad round (e.g. the database was busy)
                log.exception("dispatch failed")
            try:
                await asyncio.wait_for(runner.wake.wait(), timeout=self.settings.dispatch_interval_seconds)
            except TimeoutError:
                pass

    async def dispatch_ready(self, runner: _Runner | None = None) -> int:
        """Start every queued job that may start now; returns how many were started."""
        runner = runner or (self._runners[0] if self._runners else None)
        limits = limits_from(self.settings)
        started = 0
        while True:
            job = await self.accounts.claim_next(limits, now=self.store.now())
            if job is None:
                return started
            started += 1
            task = asyncio.create_task(self._run(job))
            if runner is not None:
                runner.runs.add(task)
                task.add_done_callback(runner.runs.discard)

    async def _run(self, job: dict) -> None:
        job_id = job["id"]
        stored_as = (job.get("file") or {}).get("stored_as")
        path = self.files.path_of(stored_as) if stored_as else None
        try:
            outcome = await run_job(self.client, self.store, job, str(path) if path else None)
            if outcome.slot == "release":
                await self.accounts.release(job_id)
            elif outcome.slot == "refund":
                await self.accounts.refund(job_id)
            elif outcome.service_job_id:
                await self.accounts.set_slot_service_job(job_id, outcome.service_job_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("dispatch run failed", extra={"job_id": job_id})
            await self.store.fail_job(
                job_id, "internal_error", detail="Something went wrong on the server. Please try again.", status=500
            )
            await self.accounts.release(job_id)
        finally:
            self.notify()


class ProcessLock:
    """Refuse to start a second backend process on the same DATA_DIR or the same database.

    The dispatcher and the job slots assume one process (uvicorn with one worker); a second one
    would dispatch the same queue twice, and its sweeper would treat the other's files as orphans.
    Two locks, both released automatically when the process dies (even after a crash), so a stale
    lock never blocks a restart:

    - ``flock`` on ``DATA_DIR/.backend.lock`` (the uploaded files);
    - a PostgreSQL session advisory lock, held on its own connection for the app's lifetime (the
      queue and accounting), keyed by the schema."""

    def __init__(self, data_dir: Path, database: Database | None = None) -> None:
        self.path = Path(data_dir) / ".backend.lock"
        self._fd: int | None = None
        self._database = database
        self._connection = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            _lock_file(fd)
        except OSError:
            os.close(fd)
            raise RuntimeError(
                "Another backend process is already using this DATA_DIR. Run uvicorn with a single "
                "worker (no --workers), or give each process its own DATA_DIR."
            ) from None
        self._fd = fd
        if self._database is not None:
            connection = self._database.connect_unpooled(autocommit=True)
            key = f"ocr-platform:backend:{self._database.schema}"
            locked = connection.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (key,)).fetchone()[0]
            if not locked:
                connection.close()
                self.release()
                raise RuntimeError(
                    "Another backend process is already using this database. Run uvicorn with a single "
                    "worker (no --workers); several backends cannot share one queue."
                )
            self._connection = connection

    def release(self) -> None:
        if self._connection is not None:
            self._connection.close()  # ends the session, which releases the advisory lock
            self._connection = None
        if self._fd is not None:
            _unlock_file(self._fd)
            os.close(self._fd)
            self._fd = None
