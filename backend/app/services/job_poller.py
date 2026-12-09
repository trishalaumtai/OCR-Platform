"""The background job poller: stores results of long documents even if nobody is waiting.

The OCR service keeps a finished job for about an hour (its ``OCR_JOB_TTL_SECONDS``) and then
drops it. If the user closes the tab, nothing would fetch the result in time, so this task checks
every processing job every ``JOB_POLL_INTERVAL_SECONDS`` (15 s by default), starting immediately at
startup (which also picks up jobs left over from a restart):

- a finished result is stored at once; a job the service reports as failed is marked failed;
- a job older than the service's TTL can never finish and is marked failed;
- a job with no service job id is a synchronous request still in progress, unless it is older
  than the request timeout, in which case the platform died mid-request and it is marked failed.

The browser's own poll does the same check for its job, so whichever runs first stores the result
(the store's conditional writes make running both safe). Logs carry counts only.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from ..config import Settings
from ..storage.documents import DocumentStore, parse_time
from .document_processing import check_service_job
from .ocr_client import OcrClient

log = logging.getLogger(__name__)


async def poll_jobs_once(client: OcrClient, store: DocumentStore, settings: Settings) -> dict:
    summary = {"checked": 0, "done": 0, "failed": 0, "waiting": 0, "unreachable": 0}
    now = store.now()
    service_ttl = timedelta(seconds=settings.ocr_service_job_ttl_seconds)
    request_limit = timedelta(seconds=settings.ocr_request_timeout + 60)
    for stored in await store.processing_jobs():
        summary["checked"] += 1
        age = now - parse_time(stored["created_at"])
        if age > service_ttl:
            await store.fail_job(stored["id"], "job_expired_at_service")
            summary["failed"] += 1
            continue
        if not stored.get("service_job_id"):
            if age > request_limit:
                await store.fail_job(stored["id"], "job_not_submitted")
                summary["failed"] += 1
            else:
                summary["waiting"] += 1  # a synchronous OCR request is still running
            continue
        outcome = await check_service_job(client, store, stored)
        key = outcome if outcome in ("done", "failed", "unreachable") else "waiting"
        summary[key] += 1
    if summary["checked"]:
        log.info("job poll", extra=summary)
    return summary


async def run_job_poller(client: OcrClient, store: DocumentStore, settings: Settings) -> None:
    log.info("job poller started", extra={"interval_seconds": settings.job_poll_interval_seconds})
    try:
        while True:
            try:
                await poll_jobs_once(client, store, settings)
            except Exception:  # keep polling after a bad run
                log.exception("job poll failed")
            await asyncio.sleep(settings.job_poll_interval_seconds)
    except asyncio.CancelledError:
        log.info("job poller stopped")
