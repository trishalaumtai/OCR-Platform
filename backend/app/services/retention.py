"""The retention sweeper: deletes every job and its stored file after RETENTION_HOURS (24 h).

Every ``SWEEPER_INTERVAL_SECONDS`` (5 minutes by default) it:

1. deletes expired jobs (their JSON documents) and then their stored files;
2. as a safety net for the retention promise, removes stored files that no job refers to any more
   once they are older than the retention window (e.g. after a crash between deleting a job and
   its file), and abandoned partial uploads older than an hour;
3. prunes accounting records no limit needs any more (expired sessions, old rate-limit events,
   page charges from before yesterday UTC, long-released job slots). Page charges are never
   removed together with documents: deleting or expiring a document does not give pages back;
4. VACUUMs the document tables when anything was deleted, so the space of deleted results is reused.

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
from ..storage.documents import DocumentStore
from ..storage.files import FileStore

log = logging.getLogger(__name__)

PARTIAL_UPLOAD_MAX_AGE = 3600


class RetentionSweeper:
    def __init__(
        self, store: DocumentStore, files: FileStore, settings: Settings, accounts: AccountStore | None = None
    ) -> None:
        self._accounts = accounts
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
            orphans = self._files.remove_stale(
                keep=await self._store.stored_paths(),
                files_older_than=self._settings.retention_hours * 3600,
                incoming_older_than=PARTIAL_UPLOAD_MAX_AGE,
                now=wall_clock if wall_clock is not None else time.time(),
            )
            pruned = await self._accounts.prune(rate_window_seconds=60) if self._accounts else {}
            compacted = await self._store.compact() if expired else "skipped"
        summary = {
            "expired_jobs_deleted": len(expired),
            "files_unlinked": unlinked,
            "orphans_removed": orphans,
            "accounting_rows_pruned": sum(pruned.values()),
            "vacuum": compacted,
        }
        log.info("retention sweep", extra=summary)
        return summary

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
