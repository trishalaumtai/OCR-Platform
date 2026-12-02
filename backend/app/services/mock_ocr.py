"""Mock OCR client: returns predefined, contract-valid results without any network access.

Fixtures live in ``app/mocks/fixtures/*.json``. Each success fixture is a complete
``OcrResult`` exactly as the OCR service would return it; the failure fixture holds
the HTTP status and ``{"detail": ...}`` body the service returns on an upstream failure.

The fixture content is synthetic and has nothing to do with the uploaded file. The
response says so in ``simulated``/``notice``, and the fixture keeps its own
``document_name`` rather than pretending to be the uploaded document.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..config import Settings
from ..errors import PlatformError
from ..schemas.ocr_service import OcrResult
from ..schemas.platform import MockScenario, MockScenarioInfo, ServiceOptions
from .file_service import ValidatedDocument
from .media import placeholder_png
from .ocr_client import OcrJob, OcrRun

log = logging.getLogger(__name__)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "mocks" / "fixtures"

MOCK_NOTICE = (
    "Simulated OCR result from mock mode. The content below is predefined sample data "
    "and was NOT recognised from the uploaded document."
)


@dataclass(frozen=True)
class ScenarioSpec:
    fixture: str
    label: str
    description: str


SCENARIOS: dict[MockScenario, ScenarioSpec] = {
    MockScenario.standard: ScenarioSpec(
        "standard_text.json", "Standard text", "One clean page with a title, headings, paragraphs and a list item."
    ),
    MockScenario.multi_page: ScenarioSpec(
        "multi_page.json", "Multi-page", "Three-page PDF with a text layer on every page."
    ),
    MockScenario.table: ScenarioSpec("table.json", "Table", "A page with a caption and a LaTeX tabular table."),
    MockScenario.formula: ScenarioSpec("formula.json", "Formulas", "A worked example with LaTeX formulas."),
    MockScenario.pictures: ScenarioSpec(
        "pictures.json", "Pictures and captions", "Pictures with VLM descriptions, crop URLs and captions."
    ),
    MockScenario.quality_warnings: ScenarioSpec(
        "quality_warnings.json",
        "Quality warnings",
        "Fallback engine with confidence scores, a trimmed page and processing warnings.",
    ),
    MockScenario.empty: ScenarioSpec(
        "empty.json", "Empty / partial", "One page with no recognised text and one partially recognised page."
    ),
    MockScenario.failure: ScenarioSpec(
        "failure.json", "Processing failure", "The OCR service fails (HTTP 502), as when parse and fallback both fail."
    ),
    MockScenario.long_document: ScenarioSpec(
        "long_document.json",
        "Long document (background job)",
        "A 12-page result processed as a background job: queued, then running, then done (as the service does over 10 pages).",
    ),
}

# Mock jobs kept in memory (oldest dropped first), like the service's own in-memory job store.
MAX_MOCK_JOBS = 100


@dataclass
class _MockJob:
    created: float
    options: ServiceOptions


def scenario_catalogue() -> list[MockScenarioInfo]:
    return [MockScenarioInfo(id=key, label=spec.label, description=spec.description) for key, spec in SCENARIOS.items()]


@lru_cache(maxsize=None)
def load_fixture_json(filename: str) -> dict:
    return json.loads((FIXTURES_DIR / filename).read_text(encoding="utf-8"))


def load_result_fixture(scenario: MockScenario) -> OcrResult:
    """Load and validate a success fixture. Raises if the fixture breaks the contract."""
    return OcrResult.model_validate(load_fixture_json(SCENARIOS[scenario].fixture))


def apply_picture_options(result: OcrResult, options: ServiceOptions) -> OcrResult:
    """Make a fixture consistent with the picture options, as the real service would be.

    Without ``describe_pictures`` the service writes no descriptions (and so reports no
    caption failures); without ``include_crops`` it sets no ``image_url``. ``mode`` and
    ``engine`` are not simulated: the fixture content stays as recorded.
    """
    result = result.model_copy(deep=True)
    for page in result.pages:
        for element in page.elements:
            if element.type != "Picture":
                continue
            if not options.describe_pictures:
                element.description = ""
            if not options.include_crops:
                element.image_url = None
    if not options.describe_pictures:
        result.warnings = [w for w in result.warnings if "picture caption" not in w]
    return result


class MockOcrClient:
    source = "mock"

    def __init__(self, settings: Settings, clock: Callable[[], float] = time.monotonic):
        self._delay = settings.ocr_mock_delay_seconds
        self._job_seconds = settings.ocr_mock_job_seconds
        self._clock = clock  # tests pass a fake clock to step through queued -> running -> done
        self._jobs: OrderedDict[str, _MockJob] = OrderedDict()

    async def process(
        self,
        document: ValidatedDocument,
        options: ServiceOptions,
        mock_scenario: MockScenario | None = None,
    ) -> OcrRun | OcrJob:
        scenario = mock_scenario or MockScenario.standard
        log.info(
            "mock OCR request",
            extra={"scenario": scenario.value, "format": document.detected_format, "size_bytes": document.size_bytes},
        )
        if self._delay:
            await asyncio.sleep(self._delay)  # lets the UI show its loading state

        if scenario is MockScenario.failure:
            failure = load_fixture_json(SCENARIOS[scenario].fixture)
            raise PlatformError(
                failure["status_code"],
                "ocr_service_failed",
                f"Simulated failure: the OCR service returned HTTP {failure['status_code']} ({failure['body']['detail']}).",
                simulated=True,
            )

        if scenario is MockScenario.long_document:
            job_id = f"mock-job-{uuid.uuid4().hex[:12]}"
            self._jobs[job_id] = _MockJob(created=self._clock(), options=options)
            while len(self._jobs) > MAX_MOCK_JOBS:
                self._jobs.popitem(last=False)
            return OcrJob(job_id=job_id, status="queued", source="mock", simulated=True)

        return OcrRun(
            result=apply_picture_options(load_result_fixture(scenario), options),
            source="mock",
            simulated=True,
            notice=MOCK_NOTICE,
            mock_scenario=scenario,
        )

    async def fetch_media(self, job_id: str, filename: str) -> bytes:
        # Mock results have no real crops: every picture gets the same, obviously fake placeholder.
        return placeholder_png()

    async def get_job(self, job_id: str) -> OcrJob:
        job = self._jobs.get(job_id)
        if job is None:
            raise PlatformError(404, "job_not_found", "This processing job no longer exists. Please process the document again.")
        elapsed = self._clock() - job.created
        if elapsed < self._job_seconds / 4:
            status = "queued"
        elif elapsed < self._job_seconds:
            status = "running"
        else:
            result = apply_picture_options(load_result_fixture(MockScenario.long_document), job.options)
            return OcrJob(job_id=job_id, status="done", source="mock", simulated=True, result=result)
        return OcrJob(job_id=job_id, status=status, source="mock", simulated=True)
