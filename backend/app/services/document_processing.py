"""Orchestrates one "process this document" request: goal -> options -> OCR client -> response."""

from __future__ import annotations

from ..schemas.platform import (
    ExpertOverrides,
    ExtractionGoal,
    MockScenario,
    ProcessDocumentResponse,
    UploadedFileInfo,
)
from .file_service import ValidatedDocument
from .ocr_client import OcrClient
from .processing_policy import resolve_options


async def process_document(
    client: OcrClient,
    document: ValidatedDocument,
    goal: ExtractionGoal,
    overrides: ExpertOverrides | None = None,
    mock_scenario: MockScenario | None = None,
) -> ProcessDocumentResponse:
    options = resolve_options(goal, overrides)
    run = await client.process(document, options, mock_scenario)
    return ProcessDocumentResponse(
        source=run.source,
        simulated=run.simulated,
        notice=run.notice,
        mock_scenario=run.mock_scenario,
        goal=goal,
        options=options,
        expert_overrides_used=bool(overrides and not overrides.is_empty()),
        uploaded_file=UploadedFileInfo(
            filename=document.filename,
            content_type=document.content_type,
            size_bytes=document.size_bytes,
            detected_format=document.detected_format,
        ),
        result=run.result,
    )
