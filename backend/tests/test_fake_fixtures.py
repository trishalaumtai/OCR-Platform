"""The fake OCR service (tests/fakes/) must answer exactly as the real service's contract says:
every fixture is a complete, valid ``OcrResult``, and so is what the fake builds from it."""

import pytest

from app.schemas.ocr_service import ELEMENT_TYPES, OcrResult

from .fakes.ocr_service import FIXTURES_DIR, SCENARIOS, SUCCESS_SCENARIOS, build_result, load_fixture_json, scenario_for_filename


def test_every_scenario_has_a_fixture():
    assert all((FIXTURES_DIR / name).is_file() for name in SCENARIOS.values())


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS)
def test_fixture_round_trips_through_contract(scenario):
    raw = load_fixture_json(scenario)
    # Round-trip equality proves there are no unknown/misspelt fields and no missing ones.
    assert OcrResult.model_validate(raw).model_dump(mode="json") == raw


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS)
@pytest.mark.parametrize("describe, crops", [(True, True), (False, False)])
def test_built_results_follow_the_contract(scenario, describe, crops):
    raw = build_result(scenario, job_id="fake-x-1", document_name="up.pdf", describe_pictures=describe, include_crops=crops)
    assert OcrResult.model_validate(raw).model_dump(mode="json") == raw
    assert (raw["job_id"], raw["document_name"]) == ("fake-x-1", "up.pdf")
    urls = [e["image_url"] for p in raw["pages"] for e in p["elements"] if e["image_url"]]
    assert all(url.startswith("/media/fake-x-1/picture_") for url in urls)
    assert bool(urls) == (crops and scenario == "pictures")


@pytest.mark.parametrize(
    "filename, scenario",
    [("a.pdf", "standard"), ("Invoice-Table.pdf", "table"), ("x-failure.png", "failure"),
     ("long_document.pdf", "long_document"), ("long-document 2.pdf", "long_document"),
     ("scan pictures.png", "pictures"), ("multi-page.pdf", "multi_page"), ("quality.pdf", "quality_warnings"),
     ("formula.png", "formula"), ("empty.pdf", "empty"), (None, "standard")],
)
def test_file_name_keywords_pick_the_scenario(filename, scenario):
    assert scenario_for_filename(filename) == scenario


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS)
def test_fixture_is_internally_consistent(scenario):
    result = OcrResult.model_validate(load_fixture_json(scenario))
    assert result.page_count == len(result.pages)
    assert [p.page_number for p in result.pages] == list(range(result.page_count))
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
    results = {s: OcrResult.model_validate(load_fixture_json(s)) for s in SUCCESS_SCENARIOS}
    all_elements = [e for r in results.values() for p in r.pages for e in p.elements]
    assert set(ELEMENT_TYPES) <= {e.type for e in all_elements}
    assert results["multi_page"].page_count > 1
    assert {p.quality for r in results.values() for p in r.pages} == {"ok", "review", "empty"}
    assert any(e.confidence is not None for e in all_elements)
    assert any(p.trimmed for r in results.values() for p in r.pages)
    assert results["quality_warnings"].warnings


def test_failure_fixture_matches_service_error_shape():
    raw = load_fixture_json("failure")
    assert raw["status_code"] == 502 and isinstance(raw["body"]["detail"], str)


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS)
def test_page_warnings_refer_to_real_pages(scenario):
    """The review page files "page N: ..." warnings under page N, so N must exist."""
    import re

    result = OcrResult.model_validate(load_fixture_json(scenario))
    page_numbers = {p.page_number for p in result.pages}
    for warning in result.warnings:
        match = re.match(r"page (\d+): ", warning)
        if match:
            assert int(match.group(1)) in page_numbers, warning
