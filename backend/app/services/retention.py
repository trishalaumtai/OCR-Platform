"""The retention sweeper: deletes every job and its stored file after RETENTION_HOURS (24 h).

Every ``SWEEPER_INTERVAL_SECONDS`` (5 minutes by default) it:

1. deletes expired jobs (their JSON documents) and then their stored files;
2. as a safety net for the retention promise, removes stored files that no job refers to any more
   once they are older than the retention window (e.g. after a crash between deleting a job and
   its file), and abandoned partial uploads older than an hour;
3. deletes expired AI tool results (they expire with their document) and expired ZIP exports (an export expires with the earliest of its documents) and their
   files, and removes files in DATA_DIR/exports that no export owns (ZIPs of deleted exports,
   partial ZIPs nothing is building, scratch files older than an hour);
4. prunes accounting records no limit needs any more (expired sessions, old rate-limit events,
   page charges from before yesterday UTC, long-released job slots). Page charges are never
   removed together with documents: deleting or expiring a document does not give pages back;
5. VACUUMs the document tables when anything was deleted, so the space of deleted results is reused.

Expiry is also enforced on every read (``expires_at``), so an expired job is invisible even
before the sweeper removes it. Logs carry counts only, never file names or document text; the
log line doubles as the sweeper's heartbeat.
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..config import Settings
from ..storage.accounts import AccountStore
from ..storage.ai_tasks import AiTaskStore
from ..storage.documents import DocumentStore
from ..storage.export_files import ExportFiles
from ..storage.files import FileStore

log = logging.getLogger(__name__)

PARTIAL_UPLOAD_MAX_AGE = 3600


class RetentionSweeper:
    def __init__(
        self,
        store: DocumentStore,
        files: FileStore,
        settings: Settings,
        accounts: AccountStore | None = None,
        export_files: ExportFiles | None = None,
        ai_tasks: AiTaskStore | None = None,
    ) -> None:
        self._ai_tasks = ai_tasks
        self._accounts = accounts
        self._export_files = export_files
        self._store = store
        self._files = files
        self._settings = settings
        self._lock = asyncio.Lock()

    async def sweep_once(self, *, wall_clock: float | None = None) -> dict:
        async with self._lock:
            expired = await self._store.take_expired()
            unlinked = sum(
                1
                for job in expired
                if (job.get("file") or {}).get("stored_as") and self._files.unlink(job["file"]["stored_as"])
            )
            now = wall_clock if wall_clock is not None else time.time()
            orphans = self._files.remove_stale(
                keep=await self._store.stored_paths(),
                files_older_than=self._settings.retention_hours * 3600,
                incoming_older_than=PARTIAL_UPLOAD_MAX_AGE,
                now=now,
            )
            exports_deleted, export_files_removed = await self._sweep_exports(now)
            # AI tool results expire with their document (and go if the document is gone).
            ai_tasks_deleted = await self._ai_tasks.take_expired() if self._ai_tasks else 0
            pruned = await self._accounts.prune(rate_window_seconds=60) if self._accounts else {}
            compacted = await self._store.compact() if expired else "skipped"
        summary = {
            "expired_jobs_deleted": len(expired),
            "files_unlinked": unlinked,
            "orphans_removed": orphans,
            "expired_exports_deleted": exports_deleted,
            "export_files_removed": export_files_removed,
            "ai_tasks_deleted": ai_tasks_deleted,
            "accounting_rows_pruned": sum(pruned.values()),
            "vacuum": compacted,
        }
        log.info("retention sweep", extra=summary)
        return summary

    async def _sweep_exports(self, now: float) -> tuple[int, int]:
        """Expired ZIP exports (and their files), then files in DATA_DIR/exports that no export owns:
        ZIPs of deleted exports, partial ZIPs nothing is building, scratch files left by a crash."""
        expired = await self._store.take_expired_exports()
        if self._export_files is None:
            return len(expired), 0
        removed = sum([await asyncio.to_thread(self._export_files.remove, export_id) for export_id in expired])
        states = await self._store.export_states()
        removed += await asyncio.to_thread(
            self._export_files.remove_stale, states=states, tmp_older_than=PARTIAL_UPLOAD_MAX_AGE, now=now
        )
        return len(expired), removed

    async def run_forever(self) -> None:
        log.info(
            "sweeper started",
            extra={
                "interval_seconds": self._settings.sweeper_interval_seconds,
                "retention_hours": self._settings.retention_hours,
            },
        )
        try:
            while True:
                # First sweep at startup (catches up on anything that expired while the backend was off).
                try:
                    await self.sweep_once()
                except Exception:  # keep sweeping after a bad run
                    log.exception("retention sweep failed")
                await asyncio.sleep(self._settings.sweeper_interval_seconds)
        except asyncio.CancelledError:
            log.info("sweeper stopped")
