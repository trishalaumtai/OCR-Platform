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
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..config import Settings
from ..errors import PlatformError
from ..schemas.ocr_service import OcrResult
from ..schemas.platform import MockScenario, MockScenarioInfo, ServiceOptions
from .file_service import ValidatedDocument
from .ocr_client import OcrRun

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
}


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

    def __init__(self, settings: Settings):
        self._delay = settings.ocr_mock_delay_seconds

    async def process(
        self,
        document: ValidatedDocument,
        options: ServiceOptions,
        mock_scenario: MockScenario | None = None,
    ) -> OcrRun:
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

        return OcrRun(
            result=apply_picture_options(load_result_fixture(scenario), options),
            source="mock",
            simulated=True,
            notice=MOCK_NOTICE,
            mock_scenario=scenario,
        )
