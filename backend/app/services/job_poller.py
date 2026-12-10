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

It also frees active-job slots (storage/accounts.py), and only when the job has really ended: a
slot whose document was deleted stays taken while the OCR service may still be working on it,
because deleting a document does not stop the service (it has no cancel endpoint).
- a slot whose job finished or failed is freed, except after a timeout or a restart mid-request
  (the service may still be working): those are treated like a running synchronous request;
- a queued job without its document is asked about until the service says done/error/unknown, or
  until it is older than the service's TTL;
- a synchronous request's slot is freed once it is older than OCR_REQUEST_TIMEOUT + 60 s, by which
  time the platform's request has ended (the service is not asked: it has no job id for it).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta

from ..config import Settings
from ..storage.accounts import AccountStore
from ..storage.documents import DocumentStore, parse_time
from ..errors import PlatformError
from .document_processing import check_service_job
from .ocr_client import OcrClient

log = logging.getLogger(__name__)

# Failures after which the OCR service may still be working on the document.
UNCERTAIN_FAILURES = ("ocr_service_timeout", "job_not_submitted")


async def poll_jobs_once(
    client: OcrClient, store: DocumentStore, settings: Settings, accounts: AccountStore | None = None
) -> dict:
    summary = {"checked": 0, "done": 0, "failed": 0, "waiting": 0, "unreachable": 0, "slots_freed": 0}
    now = store.now()
    service_ttl = timedelta(seconds=settings.ocr_service_job_ttl_seconds)
    request_limit = timedelta(seconds=settings.ocr_request_timeout + 60)
    for stored in await store.processing_jobs():
        summary["checked"] += 1
        age = now - parse_time(stored.get("started_at") or stored["created_at"])  # time since it was sent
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
    if accounts is not None:
        summary["slots_freed"] = await free_finished_slots(client, store, settings, accounts)
    if summary["checked"] or summary["slots_freed"]:
        log.info("job poll", extra=summary)
    return summary


async def free_finished_slots(client: OcrClient, store: DocumentStore, settings: Settings, accounts: AccountStore) -> int:
    """Release the active-job slots of jobs that have ended (see the module docstring)."""
    now = accounts.now()
    service_ttl = timedelta(seconds=settings.ocr_service_job_ttl_seconds)
    request_limit = timedelta(seconds=settings.ocr_request_timeout + 60)
    freed = 0
    for slot in await accounts.active_slots():
        age = now - parse_time(slot["created_at"])
        job = await store.get_job(slot["job_id"])
        # After a timeout or a restart mid-request the service may still be working on it.
        timed_out = job is not None and (job.get("error") or {}).get("code") in UNCERTAIN_FAILURES
        if job is not None and job["status"] != "processing" and not timed_out:
            ended = True
        elif not slot["service_job_id"]:
            ended = age > request_limit
        elif age > service_ttl:
            ended = True
        elif job is not None:
            ended = False  # still processing: the loop above keeps checking it with the service
        else:
            ended = await _service_job_ended(client, slot["service_job_id"])
        if ended and await accounts.release(slot["job_id"]):
            freed += 1
    return freed


async def _service_job_ended(client: OcrClient, service_job_id: str) -> bool:
    try:
        job = await client.get_job(service_job_id)
    except PlatformError as error:
        return error.status_code == 404  # the service no longer knows it; otherwise ask again later
    return job.status in ("done", "error")


async def run_job_poller(
    client: OcrClient,
    store: DocumentStore,
    settings: Settings,
    accounts: AccountStore | None = None,
    on_slots_freed: Callable[[], None] | None = None,
) -> None:
    log.info("job poller started", extra={"interval_seconds": settings.job_poll_interval_seconds})
    try:
        while True:
            try:
                summary = await poll_jobs_once(client, store, settings, accounts)
                if on_slots_freed and (summary["slots_freed"] or summary["done"] or summary["failed"]):
                    on_slots_freed()  # the dispatcher can start the next queued document
            except Exception:  # keep polling after a bad run
                log.exception("job poll failed")
            await asyncio.sleep(settings.job_poll_interval_seconds)
    except asyncio.CancelledError:
        log.info("job poller stopped")
