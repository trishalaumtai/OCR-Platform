"""Orchestrates "process this document": goal -> options -> stored job -> queue -> OCR client.

Every upload becomes one JSON job document (``build_job``), stored as ``queued`` before anything is
sent to the OCR service, so an accepted document is never lost and the upload request answers 202
at once. The dispatcher (``services/dispatcher.py``) later claims it and calls ``run_job``. A short
document comes back from the service finished and its result is stored at once; a long one comes
back as a service job, whose result is stored either when the browser polls (``get_job_status``) or
by the background poller (``services/job_poller.py``), whichever is first.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass

from ..errors import PlatformError
from ..schemas.ocr_service import OcrResult
from ..schemas.platform import (
    ExpertOverrides,
    ExtractionGoal,
    ProcessDocumentResponse,
    ProcessingJobResponse,
    ServiceOptions,
    UploadedFileInfo,
)
from ..storage.documents import DocumentStore
from ..storage.files import FileStore
from .export_support import export_availability
from .fields import reviewed_fields
from .file_service import ValidatedDocument, extension_of
from .key_information import fields_on_completion
from .ocr_client import OcrClient, OcrJob
from .picture_copies import copy_pictures
from .processing_policy import PictureOptions, resolve_options

JOB_POLL_PATH = "/api/ocr/jobs/{job_id}"
JOB_GONE = "This processing job no longer exists. Please process the document again."

log = logging.getLogger(__name__)


def _job_response(job_id: str, job: OcrJob) -> ProcessingJobResponse:
    return ProcessingJobResponse(
        status="running" if job.status == "running" else "queued",
        job_id=job_id,
        poll_url=JOB_POLL_PATH.format(job_id=job_id),
    )


def _pending_response(stored: dict, status: str = "running") -> ProcessingJobResponse:
    return ProcessingJobResponse(
        status="queued" if status == "queued" else "running",
        job_id=stored["id"],
        poll_url=JOB_POLL_PATH.format(job_id=stored["id"]),
    )


def finished_response(stored: dict, files: FileStore | None = None) -> ProcessDocumentResponse:
    """The full answer for a finished job, rebuilt from its stored document. With ``files`` (where
    the original upload is kept) it also says which export formats are available."""
    file = stored["file"]
    exports = export_availability(stored, files) if files is not None else []
    return ProcessDocumentResponse(
        job_id=stored["id"],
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
        exports=exports,
        fields=reviewed_fields(stored),
    )


def _failure(stored: dict) -> PlatformError:
    """The error a failed job answers with: the same code and status the user would have got had the
    OCR call been made in their own request (e.g. 504 ocr_service_timeout)."""
    error = stored.get("error") or {}
    code = error.get("code") or "ocr_job_failed"
    if code in ("job_not_found", "job_expired_at_service"):
        return PlatformError(404, "job_not_found", JOB_GONE)
    if code == "job_not_submitted":
        return PlatformError(
            502, "job_interrupted", "Processing was interrupted by a server restart. Please try this document again."
        )
    if code == "ocr_job_failed" or "status" not in error:
        detail = error.get("detail") or code
        return PlatformError(
            502, code if code != "internal_error" else "ocr_job_failed",
            f"The OCR service could not finish this document: {detail}",
        )
    return PlatformError(error["status"], code, error.get("detail") or code)


def queued_response(stored: dict) -> ProcessingJobResponse:
    """The 202 answer for a job that is waiting for (or being given) a processing slot."""
    return _pending_response(stored, "queued")


def build_job(
    store: DocumentStore,
    document: ValidatedDocument,
    goal: ExtractionGoal,
    owner: str,
    *,
    user_id: str,
    stored_as: str | None,
    pages: int,
    batch_id: str | None = None,
    overrides: ExpertOverrides | None = None,
    field_request: dict | None = None,
    pictures: PictureOptions | None = None,
) -> dict:
    """The job document for an accepted upload: everything the dispatcher needs to run it later
    (the OCR options are decided now, from the goal), with status ``queued``."""
    options = resolve_options(goal, overrides, pictures)
    return store.new_job(
        uuid.uuid4().hex,
        owner=owner,
        user_id=user_id,
        batch_id=batch_id,
        pages=pages,
        goal=goal.value,
        options=options.model_dump(mode="json"),
        expert_overrides_used=bool(overrides and not overrides.is_empty()),
        # key_information only: what to look for once the result is in (services/key_information.py).
        **({"field_request": field_request} if field_request is not None else {}),
        # The user's picture choices at upload (already applied to ``options``), kept for reference.
        **({"picture_options": pictures.stored()} if pictures is not None and not pictures.is_empty() else {}),
        file={
            "name": document.filename,
            "content_type": document.content_type,
            "detected_format": document.detected_format,
            "size_bytes": document.size_bytes,
            "sha256": document.sha256,
            "stored_as": stored_as,
        },
    )


def stored_document(job: dict, path: str | None) -> ValidatedDocument:
    """The stored upload of a job, as the OCR clients expect it (streamed from disk)."""
    file = job["file"]
    return ValidatedDocument(
        filename=file["name"],
        extension=extension_of(file["name"]),
        detected_format=file["detected_format"],
        content_type=file.get("content_type"),
        size_bytes=file["size_bytes"],
        sha256=file.get("sha256", ""),
        storage_path=path,
    )


@dataclass(frozen=True)
class RunOutcome:
    """What happened to one dispatched job, so the dispatcher can settle its slot and charge.

    ``slot``: "release" (the job has ended), "keep" (the OCR service may still be working on it:
    a service job, or a timeout) or "refund" (the service provably never got it: pages back too)."""

    status: str  # done | failed | service_job
    slot: str
    service_job_id: str | None = None


async def run_job(client: OcrClient, store: DocumentStore, job: dict, path: str | None) -> RunOutcome:
    """Send one claimed job (status ``processing``) to the OCR client and store what comes back.

    Never raises for an OCR problem: the job is marked failed with the error's code, so one failed
    document never stops the others. A cancelled run (shutdown) leaves the job ``processing``; the
    next startup fails it (``DocumentStore.fail_interrupted``) rather than sending it again, because
    the OCR service may already have it."""
    job_id = job["id"]
    if path is None:
        await store.fail_job(job_id, "file_missing", detail="the stored file is no longer available")
        return RunOutcome("failed", "refund")
    options = ServiceOptions.model_validate(job["options"])
    try:
        outcome = await client.process(stored_document(job, path), options)
    except PlatformError as error:
        await store.fail_job(job_id, error.code, detail=error.message, status=error.status_code)
        if error.not_dispatched:
            return RunOutcome("failed", "refund")
        # After a timeout the service may still be working: the slot stays taken until the job
        # poller frees it (OCR_REQUEST_TIMEOUT + 60 s after the job started).
        return RunOutcome("failed", "keep" if error.code == "ocr_service_timeout" else "release")
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("OCR client failed unexpectedly", extra={"job_id": job_id})
        await store.fail_job(
            job_id, "internal_error", detail="Something went wrong on the server. Please try again.", status=500
        )
        return RunOutcome("failed", "release")
    if isinstance(outcome, OcrJob):
        await store.set_service_job(job_id, outcome.job_id)
        return RunOutcome("service_job", "keep", outcome.job_id)
    await _complete(client, store, job, outcome.result)
    return RunOutcome("done", "release")


async def _complete(client: OcrClient, store: DocumentStore, stored: dict, result: OcrResult) -> bool:
    """Store a finished job's result, with its key information for a key_information job (the rules
    run in a worker thread first; a problem there never fails the job). The result's pictures are
    copied first, so they outlive the OCR service's own copy."""
    data = result.model_dump(mode="json")
    await copy_pictures(client, store, stored["id"], data, result.job_id)
    extra = await fields_on_completion(stored, data)
    return await store.complete_job(stored["id"], result=data, result_job_id=result.job_id, extra=extra)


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
        await _complete(client, store, stored, job.result)
        return "done"
    if job.status == "error":
        await store.fail_job(stored["id"], "ocr_job_failed", detail=job.error)
        return "failed"
    return "queued" if job.status == "queued" else "running"


async def get_job_status(
    client: OcrClient, store: DocumentStore, job_id: str, *, owner: str, files: FileStore | None = None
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
        return finished_response(stored, files)
    if stored["status"] == "failed":
        raise _failure(stored)
    return _pending_response(stored, "queued" if stored["status"] == "queued" else "running")
