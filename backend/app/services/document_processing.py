"""Orchestrates "process this document": goal -> options -> OCR client -> response.

A short document comes back finished (``ProcessDocumentResponse``, HTTP 200). A long one comes back
as a background job (``ProcessingJobResponse``, HTTP 202); ``get_job_status`` is then polled until
the result is ready.

Everything is persisted: the job row (with the goal, options and file metadata needed to build
the final response) is written *before* the OCR service is called, so an accepted job survives a
crash; the result is stored the moment it arrives, and only jobs started through this platform
can be polled or have their pictures proxied. See docs/DATABASE.md.
"""

from __future__ import annotations

import logging
import uuid
from uuid import UUID

from ..db.repository import FileDraft, NewJob, StoredJob, UserRepository
from ..errors import PlatformError
from ..schemas.ocr_service import OcrResult
from ..schemas.platform import (
    ExpertOverrides,
    ExtractionGoal,
    MockScenario,
    OcrSourceMode,
    ProcessDocumentResponse,
    ProcessingJobResponse,
    ServiceOptions,
    UploadedFileInfo,
)
from .file_service import ValidatedDocument
from .mock_ocr import MOCK_NOTICE
from .ocr_client import OcrClient, OcrJob
from .processing_policy import resolve_options

JOB_POLL_PATH = "/api/ocr/jobs/{job_id}"

log = logging.getLogger(__name__)


def _job_response(job_id: str, job: OcrJob) -> ProcessingJobResponse:
    status = "running" if job.status == "running" else "queued"
    return ProcessingJobResponse(
        status=status,
        job_id=job_id,
        source=job.source,
        simulated=job.simulated,
        poll_url=JOB_POLL_PATH.format(job_id=job_id),
    )


def _finished_response(
    *,
    job_id: str,
    source: OcrSourceMode,
    simulated: bool,
    goal: ExtractionGoal,
    options: ServiceOptions,
    expert_overrides_used: bool,
    mock_scenario: MockScenario | None,
    uploaded_file: UploadedFileInfo,
    result: OcrResult,
) -> ProcessDocumentResponse:
    return ProcessDocumentResponse(
        job_id=job_id,
        source=source,
        simulated=simulated,
        notice=MOCK_NOTICE if simulated else None,
        mock_scenario=mock_scenario,
        goal=goal,
        options=options,
        expert_overrides_used=expert_overrides_used,
        uploaded_file=uploaded_file,
        result=result,
    )


def _stored_to_response(stored: StoredJob, result: OcrResult) -> ProcessDocumentResponse:
    """Rebuild the finished response from a job row, without calling the OCR service."""
    return _finished_response(
        job_id=stored.id,
        source=stored.source,  # a Literal type, stored verbatim
        simulated=stored.simulated,
        goal=ExtractionGoal(stored.goal),
        options=ServiceOptions.model_validate_json(stored.options_json),
        expert_overrides_used=stored.expert_overrides_used,
        mock_scenario=MockScenario(stored.mock_scenario) if stored.mock_scenario else None,
        uploaded_file=UploadedFileInfo(
            filename=stored.original_filename,
            content_type=stored.content_type,
            size_bytes=stored.size_bytes,
            detected_format=stored.detected_format,
        ),
        result=result,
    )


async def process_document(
    client: OcrClient,
    document: ValidatedDocument,
    goal: ExtractionGoal,
    repository: UserRepository,
    user_id: UUID,
    *,
    overrides: ExpertOverrides | None = None,
    mock_scenario: MockScenario | None = None,
    file: FileDraft | None = None,
) -> ProcessDocumentResponse | ProcessingJobResponse:
    options = resolve_options(goal, overrides)
    uploaded_file = UploadedFileInfo(
        filename=document.filename,
        content_type=document.content_type,
        size_bytes=document.size_bytes,
        detected_format=document.detected_format,
    )
    scenario_used = mock_scenario if client.source == "mock" else None
    job_id = uuid.uuid4().hex
    # The job row is written before the OCR call: if the platform dies mid-request the
    # document is already on disk and the job is reconciled at the next startup.
    await repository.create_job(
        NewJob(
            id=job_id,
            user_id=user_id,
            source=client.source,
            simulated=client.source == "mock",
            goal=goal.value,
            options_json=options.model_dump_json(),
            expert_overrides_used=bool(overrides and not overrides.is_empty()),
            mock_scenario=scenario_used,
            original_filename=document.filename,
            content_type=document.content_type,
            detected_format=document.detected_format,
            size_bytes=document.size_bytes,
            file=file,
        )
    )
    try:
        outcome = await client.process(document, options, mock_scenario)
    except PlatformError as error:
        await repository.fail_job(job_id, error.code, error_detail=error.message)
        raise
    except Exception:
        log.exception("OCR client failed unexpectedly", extra={"job_id": job_id})
        await repository.fail_job(job_id, "internal_error")
        raise
    if isinstance(outcome, OcrJob):
        await repository.set_service_job(job_id, outcome.job_id)
        return _job_response(job_id, outcome)
    # Store the result as soon as it is known; nothing is lost if the browser goes away now.
    await repository.complete_job(job_id, result_json=outcome.result.model_dump_json())
    await repository.set_service_job(job_id, outcome.result.job_id)
    response = _finished_response(
        job_id=job_id,
        source=outcome.source,
        simulated=outcome.simulated,
        goal=goal,
        options=options,
        expert_overrides_used=bool(overrides and not overrides.is_empty()),
        mock_scenario=scenario_used,
        uploaded_file=uploaded_file,
        result=outcome.result,
    )
    # The mock and live clients may carry their own notice/scenario; keep theirs.
    return response.model_copy(update={"notice": outcome.notice, "mock_scenario": outcome.mock_scenario})


async def get_job_status(
    client: OcrClient,
    repository: UserRepository,
    job_id: str,
    *,
    user_id: UUID | None = None,
) -> ProcessDocumentResponse | ProcessingJobResponse:
    stored = await repository.get_job(job_id, owner_id=user_id)
    if stored is None:
        # Unknown, expired, deleted, or not started through this platform: never forwarded to the service.
        raise PlatformError(404, "job_not_found", "This processing job no longer exists. Please process the document again.")
    if stored.status == "done" and stored.result_json is not None:
        return _stored_to_response(stored, OcrResult.model_validate_json(stored.result_json))
    if stored.status == "failed":
        raise PlatformError(
            502,
            "ocr_job_failed",
            f"The OCR service could not finish this document: {stored.error_detail or stored.error_code or 'unknown error'}",
            simulated=stored.simulated,
        )
    if stored.service_job_id is None:
        # The service call never completed (restart mid-request): nothing to re-check.
        await repository.fail_job(job_id, "job_not_submitted")
        raise PlatformError(
            502,
            "ocr_job_failed",
            "The OCR service never accepted this document. Please process the document again.",
            simulated=stored.simulated,
        )
    try:
        job = await client.get_job(stored.service_job_id)
    except PlatformError as error:
        if error.status_code == 404:
            # The service dropped the job (its ~1h TTL): it can never complete now.
            await repository.fail_job(job_id, "job_not_found")
        raise  # transient service problems (auth, timeouts) do not fail the job
    if job.status == "error":
        await repository.fail_job(job_id, "ocr_job_failed", error_detail=job.error)
        raise PlatformError(
            502,
            "ocr_job_failed",
            f"The OCR service could not finish this document: {job.error or 'unknown error'}",
            simulated=job.simulated,
        )
    if job.status == "done" and job.result is not None:
        await repository.complete_job(job_id, result_json=job.result.model_dump_json())
        await repository.set_service_job(job_id, job.result.job_id)
        return _stored_to_response(
            await repository.get_job(job_id, owner_id=user_id), job.result
        )
    return _job_response(job_id, job)
