"""Orchestrates "process this document": goal -> options -> OCR client -> stored job -> response.

Every job is one JSON document in the store (``storage/documents.py``), written *before* the OCR
service is called, so an accepted document is never lost. A short document comes back finished
(HTTP 200) and its result is stored at once. A long one comes back as a background job (HTTP 202):
its result is stored either when the browser polls (``get_job_status``) or, if the browser has
gone, by the background poller (``services/job_poller.py``), whichever is first.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable

from ..errors import PlatformError
from ..schemas.ocr_service import OcrResult
from ..schemas.platform import (
    ExpertOverrides,
    ExtractionGoal,
    MockScenario,
    ProcessDocumentResponse,
    ProcessingJobResponse,
    ServiceOptions,
    UploadedFileInfo,
)
from ..storage.documents import DocumentStore
from .file_service import ValidatedDocument
from .mock_ocr import MOCK_NOTICE
from .ocr_client import OcrClient, OcrJob
from .processing_policy import resolve_options

JOB_POLL_PATH = "/api/ocr/jobs/{job_id}"
JOB_GONE = "This processing job no longer exists. Please process the document again."

log = logging.getLogger(__name__)


def _job_response(job_id: str, job: OcrJob) -> ProcessingJobResponse:
    return ProcessingJobResponse(
        status="running" if job.status == "running" else "queued",
        job_id=job_id,
        source=job.source,
        simulated=job.simulated,
        poll_url=JOB_POLL_PATH.format(job_id=job_id),
    )


def _pending_response(stored: dict, status: str = "running") -> ProcessingJobResponse:
    return ProcessingJobResponse(
        status="queued" if status == "queued" else "running",
        job_id=stored["id"],
        source=stored["source"],
        simulated=stored["simulated"],
        poll_url=JOB_POLL_PATH.format(job_id=stored["id"]),
    )


def finished_response(stored: dict) -> ProcessDocumentResponse:
    """The full answer for a finished job, rebuilt from its stored document."""
    file = stored["file"]
    return ProcessDocumentResponse(
        job_id=stored["id"],
        source=stored["source"],
        simulated=stored["simulated"],
        notice=MOCK_NOTICE if stored["simulated"] else None,
        mock_scenario=MockScenario(stored["mock_scenario"]) if stored.get("mock_scenario") else None,
        goal=ExtractionGoal(stored["goal"]),
        options=ServiceOptions.model_validate(stored["options"]),
        expert_overrides_used=stored["expert_overrides_used"],
        uploaded_file=UploadedFileInfo(
            filename=file["name"],
            content_type=file["content_type"],
            size_bytes=file["size_bytes"],
            detected_format=file["detected_format"],
        ),
        result=OcrResult.model_validate(stored["result"]),
        corrections=stored.get("corrections") or {},
        expires_at=stored["expires_at"],
    )


DELETED_WHILE_PROCESSING = "This document was deleted while it was being processed, so its result was not kept."


def _failure(stored: dict) -> PlatformError:
    error = stored.get("error") or {}
    detail = error.get("detail") or error.get("code") or "unknown error"
    if error.get("code") in ("job_not_found", "job_expired_at_service", "job_not_submitted"):
        return PlatformError(404, "job_not_found", JOB_GONE)
    return PlatformError(
        502,
        "ocr_job_failed",
        f"The OCR service could not finish this document: {detail}",
        simulated=stored["simulated"],
    )


async def process_document(
    client: OcrClient,
    document: ValidatedDocument,
    goal: ExtractionGoal,
    store: DocumentStore,
    owner: str,
    *,
    stored_as: str | None,
    overrides: ExpertOverrides | None = None,
    mock_scenario: MockScenario | None = None,
    reserve: Callable[[dict], Awaitable[None]] | None = None,
    on_service_job: Callable[[str, str], Awaitable[None]] | None = None,
) -> ProcessDocumentResponse | ProcessingJobResponse:
    """Store the job, then send the document to the OCR client.

    ``reserve`` stores the job document instead of ``store.create_job``: the route passes one that
    also charges the page quota and takes an active-job slot in the same transaction, and raises if
    a limit is reached, so nothing reaches the OCR client unless it succeeded. ``on_service_job`` is
    told the OCR service's job id of a queued (long) document.
    """
    options = resolve_options(goal, overrides)
    job_id = uuid.uuid4().hex
    await (reserve or store.create_job)(
        store.new_job(
            job_id,
            owner=owner,
            source=client.source,
            simulated=client.source == "mock",
            goal=goal.value,
            options=options.model_dump(mode="json"),
            expert_overrides_used=bool(overrides and not overrides.is_empty()),
            mock_scenario=mock_scenario.value if mock_scenario and client.source == "mock" else None,
            file={
                "name": document.filename,
                "content_type": document.content_type,
                "detected_format": document.detected_format,
                "size_bytes": document.size_bytes,
                "sha256": document.sha256,
                "stored_as": stored_as,
            },
        )
    )
    try:
        outcome = await client.process(document, options, mock_scenario)
    except PlatformError as error:
        await store.fail_job(job_id, error.code, detail=error.message)
        raise
    except Exception:
        log.exception("OCR client failed unexpectedly", extra={"job_id": job_id})
        await store.fail_job(job_id, "internal_error")
        raise
    if isinstance(outcome, OcrJob):
        await store.set_service_job(job_id, outcome.job_id)
        if on_service_job:
            await on_service_job(job_id, outcome.job_id)
        return _job_response(job_id, outcome)
    await store.complete_job(
        job_id, result=outcome.result.model_dump(mode="json"), result_job_id=outcome.result.job_id
    )
    stored = await store.get_job(job_id, owner=owner)
    if stored is None:
        # The user deleted the document while it was being processed: it stays deleted.
        raise PlatformError(404, "job_not_found", DELETED_WHILE_PROCESSING)
    response = finished_response(stored)
    # The mock client may carry its own notice/scenario; keep them.
    return response.model_copy(update={"notice": outcome.notice, "mock_scenario": outcome.mock_scenario})


async def check_service_job(
    client: OcrClient, store: DocumentStore, stored: dict, *, raise_errors: bool = False
) -> str:
    """Ask the OCR service about one processing job and store what it says.

    Returns "done", "failed", "queued", "running" or "unreachable". Shared by the browser's poll and the
    background poller; the store's conditional writes make it safe if both run at once. With
    ``raise_errors`` (the browser's poll) a service problem is reported to the user instead of being
    hidden; the job itself stays "processing", so a later poll can still complete it.
    """
    try:
        job = await client.get_job(stored["service_job_id"])
    except PlatformError as error:
        if error.status_code == 404:
            # The service dropped the job (restart, or its ~1 h TTL): it can never finish now.
            await store.fail_job(stored["id"], "job_not_found")
            return "failed"
        if raise_errors:
            raise
        return "unreachable"  # auth problems, timeouts, service down: try again later
    if job.status == "done" and job.result is not None:
        await store.complete_job(
            stored["id"], result=job.result.model_dump(mode="json"), result_job_id=job.result.job_id
        )
        return "done"
    if job.status == "error":
        await store.fail_job(stored["id"], "ocr_job_failed", detail=job.error)
        return "failed"
    return "queued" if job.status == "queued" else "running"


async def get_job_status(
    client: OcrClient, store: DocumentStore, job_id: str, *, owner: str
) -> ProcessDocumentResponse | ProcessingJobResponse:
    stored = await store.get_job(job_id, owner=owner)
    if stored is None:
        # Unknown, expired, deleted, or someone else's: never say which, never ask the service.
        raise PlatformError(404, "job_not_found", JOB_GONE)
    if stored["status"] == "processing" and stored.get("service_job_id"):
        outcome = await check_service_job(client, store, stored, raise_errors=True)
        if outcome in ("queued", "running"):
            return _pending_response(stored, outcome)
        stored = await store.get_job(job_id, owner=owner) or stored
    if stored["status"] == "done":
        return finished_response(stored)
    if stored["status"] == "failed":
        raise _failure(stored)
    return _pending_response(stored)
