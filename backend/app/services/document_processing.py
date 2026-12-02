"""Orchestrates "process this document": goal -> options -> OCR client -> response.

A short document comes back finished (``ProcessDocumentResponse``, HTTP 200). A long one comes back
as a background job (``ProcessingJobResponse``, HTTP 202); ``get_job_status`` is then polled until
the result is ready. The ``JobRegistry`` remembers, per job, what is needed to build the final
response (goal, options, file details), and only jobs started through this platform can be polled.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from ..errors import PlatformError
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


@dataclass(frozen=True)
class JobRecord:
    goal: ExtractionGoal
    options: ServiceOptions
    expert_overrides_used: bool
    uploaded_file: UploadedFileInfo
    mock_scenario: MockScenario | None
    created: float


class JobRegistry:
    """Jobs started through this platform, and results it returned, in memory (oldest dropped
    first, expired after a TTL). Only these may be polled or have their pictures proxied."""

    def __init__(self, max_jobs: int = 200, ttl_seconds: float = 6 * 3600, clock: Callable[[], float] = time.monotonic):
        self._jobs: OrderedDict[str, JobRecord] = OrderedDict()
        self._results: OrderedDict[str, float] = OrderedDict()
        self._max = max_jobs
        self._ttl = ttl_seconds
        self._clock = clock

    def remember_result(self, result_job_id: str) -> None:
        self._results[result_job_id] = self._clock()
        self._results.move_to_end(result_job_id)
        while len(self._results) > self._max:
            self._results.popitem(last=False)

    def knows_result(self, result_job_id: str) -> bool:
        created = self._results.get(result_job_id)
        if created is None or self._clock() - created > self._ttl:
            self._results.pop(result_job_id, None)
            return False
        return True

    def add(self, job_id: str, record: JobRecord) -> None:
        self._jobs[job_id] = record
        while len(self._jobs) > self._max:
            self._jobs.popitem(last=False)

    def get(self, job_id: str) -> JobRecord | None:
        record = self._jobs.get(job_id)
        if record and self._clock() - record.created > self._ttl:
            del self._jobs[job_id]
            return None
        return record

    def now(self) -> float:
        return self._clock()


def _job_response(job: OcrJob) -> ProcessingJobResponse:
    status = "running" if job.status == "running" else "queued"
    return ProcessingJobResponse(
        status=status,
        job_id=job.job_id,
        source=job.source,
        simulated=job.simulated,
        poll_url=JOB_POLL_PATH.format(job_id=job.job_id),
    )


def _finished(record: JobRecord, source: OcrSourceMode, simulated: bool, result) -> ProcessDocumentResponse:
    return ProcessDocumentResponse(
        source=source,
        simulated=simulated,
        notice=MOCK_NOTICE if simulated else None,
        mock_scenario=record.mock_scenario,
        goal=record.goal,
        options=record.options,
        expert_overrides_used=record.expert_overrides_used,
        uploaded_file=record.uploaded_file,
        result=result,
    )


async def process_document(
    client: OcrClient,
    document: ValidatedDocument,
    goal: ExtractionGoal,
    overrides: ExpertOverrides | None = None,
    mock_scenario: MockScenario | None = None,
    registry: JobRegistry | None = None,
) -> ProcessDocumentResponse | ProcessingJobResponse:
    options = resolve_options(goal, overrides)
    record = JobRecord(
        goal=goal,
        options=options,
        expert_overrides_used=bool(overrides and not overrides.is_empty()),
        uploaded_file=UploadedFileInfo(
            filename=document.filename,
            content_type=document.content_type,
            size_bytes=document.size_bytes,
            detected_format=document.detected_format,
        ),
        mock_scenario=mock_scenario if client.source == "mock" else None,
        created=registry.now() if registry else time.monotonic(),
    )
    outcome = await client.process(document, options, mock_scenario)
    if isinstance(outcome, OcrJob):
        if registry is None:
            raise PlatformError(500, "internal_error", "Background jobs are not available.")
        registry.add(outcome.job_id, record)
        return _job_response(outcome)
    if registry is not None:
        registry.remember_result(outcome.result.job_id)
    response = _finished(record, outcome.source, outcome.simulated, outcome.result)
    # The mock and live clients may carry their own notice/scenario; keep theirs.
    return response.model_copy(update={"notice": outcome.notice, "mock_scenario": outcome.mock_scenario})


async def get_job_status(
    client: OcrClient, registry: JobRegistry, job_id: str
) -> ProcessDocumentResponse | ProcessingJobResponse:
    record = registry.get(job_id)
    if record is None:
        # Unknown, expired, or not started through this platform: never forwarded to the service.
        raise PlatformError(404, "job_not_found", "This processing job no longer exists. Please process the document again.")
    job = await client.get_job(job_id)
    if job.status == "error":
        raise PlatformError(
            502,
            "ocr_job_failed",
            f"The OCR service could not finish this document: {job.error or 'unknown error'}",
            simulated=job.simulated,
        )
    if job.status == "done" and job.result is not None:
        registry.remember_result(job.result.job_id)
        return _finished(record, job.source, job.simulated, job.result)
    return _job_response(job)
