"""Startup reconciliation for jobs left "processing" by a restart.

The OCR service keeps a job for about an hour (its ``OCR_JOB_TTL_SECONDS``) and then
drops it, so a platform job that never finished must not stay "processing" forever:

- jobs older than the service TTL are marked failed with the clear status
  ``job_expired_at_service`` (they can never complete any more);
- younger jobs are re-polled at the service: a finished result is stored immediately,
  an errored job is marked failed, and one still queued/running keeps waiting.

Runs once at startup, right after the migrations, in the background so boot is not
slowed by it.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from ..db.repository import UserRepository
from ..errors import PlatformError
from .ocr_client import OcrClient

log = logging.getLogger(__name__)


async def reconcile_processing_jobs(
    client: OcrClient,
    repository: UserRepository,
    *,
    service_ttl_seconds: float,
    now: datetime | None = None,
) -> dict:
    summary = {"checked": 0, "completed": 0, "failed": 0, "still_running": 0, "unreachable": 0}
    now = now or repository.now()
    jobs = await repository.processing_jobs()
    for stored in jobs:
        summary["checked"] += 1
        if stored.created_at < now - timedelta(seconds=service_ttl_seconds):
            await repository.fail_job(stored.id, "job_expired_at_service")
            summary["failed"] += 1
            continue
        if stored.service_job_id is None:
            # The service call never completed (restart mid-request): nothing to re-check.
            await repository.fail_job(stored.id, "job_not_submitted")
            summary["failed"] += 1
            continue
        try:
            job = await client.get_job(stored.service_job_id)
        except PlatformError as error:
            if error.status_code in (502, 503, 504):
                # service down or transient problem: leave the job for the next startup
                summary["unreachable"] += 1
                continue
            await repository.fail_job(stored.id, error.code)
            summary["failed"] += 1
            continue
        if job.status == "done" and job.result is not None:
            await repository.complete_job(stored.id, result_json=job.result.model_dump_json())
            await repository.set_service_job(stored.id, job.result.job_id)
            summary["completed"] += 1
        elif job.status == "error":
            await repository.fail_job(stored.id, "ocr_job_failed", error_detail=job.error)
            summary["failed"] += 1
        else:
            summary["still_running"] += 1
    log.info("startup reconciliation", extra=summary)
    return summary
