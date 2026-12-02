"""Every fixture must be a complete, valid instance of the OCR service contract."""

import pytest

from app.schemas.ocr_service import ELEMENT_TYPES, OcrResult
from app.schemas.platform import MockScenario
from app.services.mock_ocr import SCENARIOS, load_fixture_json

SUCCESS_SCENARIOS = [s for s in MockScenario if s is not MockScenario.failure]


def test_every_scenario_has_a_fixture():
    assert set(SCENARIOS) == set(MockScenario)


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS, ids=lambda s: s.value)
def test_fixture_round_trips_through_contract(scenario):
    raw = load_fixture_json(SCENARIOS[scenario].fixture)
    # Round-trip equality proves there are no unknown/misspelt fields and no missing ones.
    assert OcrResult.model_validate(raw).model_dump(mode="json") == raw


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS, ids=lambda s: s.value)
def test_fixture_is_internally_consistent(scenario):
    result = OcrResult.model_validate(load_fixture_json(SCENARIOS[scenario].fixture))
    assert result.page_count == len(result.pages)
    assert [p.page_number for p in result.pages] == list(range(result.page_count))
    assert result.job_id.startswith("mock-")
    for page in result.pages:
        if page.trimmed and page.trimmed.element_index is not None:
            assert page.elements[page.trimmed.element_index].truncated
        for element in page.elements:
            assert element.type in ELEMENT_TYPES
            b = element.bbox
            assert 0 <= b.xmin < b.xmax <= 1 and 0 <= b.ymin < b.ymax <= 1
            # The contract only gives confidence for nemoretriever-ocr output.
            if element.ocr_source != "nemoretriever-ocr":
                assert element.confidence is None
            if element.type != "Picture":
                assert element.description == "" and element.image_url is None


def test_fixtures_cover_required_features():
    results = {s: OcrResult.model_validate(load_fixture_json(SCENARIOS[s].fixture)) for s in SUCCESS_SCENARIOS}
    all_elements = [e for r in results.values() for p in r.pages for e in p.elements]
    assert set(ELEMENT_TYPES) <= {e.type for e in all_elements}
    assert results[MockScenario.multi_page].page_count > 1
    assert {p.quality for r in results.values() for p in r.pages} == {"ok", "review", "empty"}
    assert any(e.confidence is not None for e in all_elements)
    assert any(p.trimmed for r in results.values() for p in r.pages)
    assert results[MockScenario.quality_warnings].warnings


def test_failure_fixture_matches_service_error_shape():
    raw = load_fixture_json(SCENARIOS[MockScenario.failure].fixture)
    assert raw["status_code"] == 502 and isinstance(raw["body"]["detail"], str)


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS, ids=lambda s: s.value)
def test_page_warnings_refer_to_real_pages(scenario):
    """The review page files "page N: ..." warnings under page N, so N must exist."""
    import re

    result = OcrResult.model_validate(load_fixture_json(SCENARIOS[scenario].fixture))
    page_numbers = {p.page_number for p in result.pages}
    for warning in result.warnings:
        match = re.match(r"page (\d+): ", warning)
        if match:
            assert int(match.group(1)) in page_numbers, warning
