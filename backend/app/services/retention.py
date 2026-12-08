"""The retention sweeper.

Every ``sweeper_interval_seconds`` (5 minutes by default) it:

1. marks jobs that have been "processing" longer than the OCR service keeps jobs as
   failed (they can never finish — see the 1h service TTL in docs/TECHNICAL_ADVICE.md);
2. hard-deletes jobs that expired (retention window) or whose soft-delete grace window
   has passed, together with their results and file rows (ON DELETE CASCADE);
3. unlinks the stored files of the deleted jobs;
4. folds the SQLite WAL back into the main database file (``PRAGMA wal_checkpoint``).

Every sweep logs its counts — never document text or filenames — which also serves as
the sweeper's heartbeat. A per-process lock stops N workers of one process from
sweeping at once; the BEGIN IMMEDIATE transaction serialises the sweep itself across
processes, so a concurrent sweep simply deletes nothing.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from ..config import Settings
from ..db.database import Database
from ..db.repository import UserRepository
from ..storage.files import FileStore

log = logging.getLogger(__name__)


class RetentionSweeper:
    def __init__(
        self,
        repository: UserRepository,
        files: FileStore,
        database: Database,
        settings: Settings,
    ) -> None:
        self._repository = repository
        self._files = files
        self._database = database
        self._settings = settings
        self._lock = asyncio.Lock()

    async def sweep_once(self, *, now: datetime | None = None) -> dict:
        now = now or self._repository.now()
        async with self._lock:
            stale = await self._repository.fail_stale_processing(
                older_than=now - timedelta(seconds=self._settings.ocr_service_job_ttl_seconds)
            )
            candidates = await self._repository.find_purgeable(
                now=now, grace_seconds=self._settings.delete_grace_minutes * 60
            )
            deleted = await self._repository.delete_jobs([candidate.job_id for candidate in candidates])
            unlinked = sum(
                1 for candidate in candidates for path in candidate.file_paths if self._files.unlink(path)
            )
            checkpoint = await self._database.checkpoint()
        summary = {
            "stale_jobs_failed": len(stale),
            "expired_jobs_deleted": deleted,
            "files_unlinked": unlinked,
            "wal_checkpoint": checkpoint,
            "alive": True,
        }
        log.info("retention sweep", extra=summary)
        return summary

    async def run_forever(self) -> None:
        log.info(
            "sweeper started",
            extra={
                "interval_seconds": self._settings.sweeper_interval_seconds,
                "retention_hours": self._settings.retention_hours,
                "delete_grace_minutes": self._settings.delete_grace_minutes,
            },
        )
        try:
            while True:
                await asyncio.sleep(self._settings.sweeper_interval_seconds)
                try:
                    await self.sweep_once()
                except Exception:  # keep sweeping after a bad run
                    log.exception("retention sweep failed")
        except asyncio.CancelledError:  # shutdown
            log.info("sweeper stopped")
