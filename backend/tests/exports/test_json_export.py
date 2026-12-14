"""Full data export (.json): schema 3.0, validated against json_schema.json for every fixture."""

from __future__ import annotations

import json

import pytest

from app.services.exports import ExportSource, write_export
from app.services.exports.json_export import PRIVATE_KEYS, build_json, json_schema

from .fixtures import PRIVATE, SERVICE_JOB, Fixture, all_fixtures, el, job_of, page
from .harness import export

FIXTURES = {f.id: f for f in all_fixtures()}


def load(fixture: Fixture) -> tuple[bytes, dict]:
    data, info = export(fixture, "json")
    assert info.media_type == "application/json" and info.filename.endswith("-ocr.json")
    return data, json.loads(data.decode("utf-8"))


def walk_keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from walk_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_keys(v)


@pytest.mark.parametrize("fid", list(FIXTURES))
def test_every_fixture_matches_the_schema_and_round_trips(fid):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    data, doc = load(FIXTURES[fid])
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=str)
    assert not errors, [e.message for e in errors[:5]]
    text = data.decode("utf-8")  # valid UTF-8
    assert text.startswith('{\n  "schema_version": "3.0",')  # readable indentation by default
    assert json.loads(json.dumps(doc, ensure_ascii=False, allow_nan=False)) == doc
    assert not [p for p in PRIVATE if p in text] and SERVICE_JOB not in text and "/media/" not in text
    assert not set(walk_keys(doc)) & PRIVATE_KEYS


def test_existing_consumers_keep_working():
    """The frontend e2e suite (frontend/e2e/batches.mjs) reads ``document`` as the file name and
    ``result.pages`` as a non-empty array, and expects no ``simulated`` key."""
    _, doc = load(FIXTURES["T02"])
    assert doc["document"] == "annual-survey-report.pdf"
    assert "simulated" not in doc
    assert isinstance(doc["result"]["pages"], list) and len(doc["result"]["pages"]) == 4
    assert doc["result"]["warnings"] == [] and doc["corrections"] == [] and doc["corrected"] is False


def test_document_metadata():
    _, doc = load(FIXTURES["T14"])
    info = doc["document_info"]
    assert info == {"name": "resit-restoran.jpg", "format": "jpg", "media_type": "application/pdf", "size_bytes": 1000,
                    "page_count": 1, "goal": "key_information", "parser": "nemotron-parse", "parser_version": "1",
                    "mode_used": "auto", "created_at": "2026-12-14T09:00:00.000000Z",
                    "completed_at": "2026-12-14T09:00:05.000000Z"}
    assert doc["exported_at"].endswith("Z")


def test_corrections_are_kept_apart_from_the_ocr():
    _, doc = load(FIXTURES["T20"])
    elements = doc["result"]["pages"][0]["elements"]
    assert (elements[0]["text"], elements[0]["corrected_text"], elements[0]["final_text"]) == (
        "Meeting Minuts", "Meeting Minutes", "Meeting Minutes")
    assert elements[1]["text"] == "Atendees: Aisha, Ben, Chong"
    assert elements[1]["corrected_text"] == "Attendees: Aisha, Ben, Chong"
    # The table cells follow the reviewed source; the OCR's own source stays in "text".
    assert "Ben" in elements[2]["text"] and elements[2]["table"]["rows"][1] == ["Book venue", "Chong"]
    assert doc["corrected"] is True and [c["page"] for c in doc["corrections"]] == [1, 1, 1]
    assert doc["corrections"][0] == {"page": 1, "element": 0, "type": "Title", "original": "Meeting Minuts",
                                     "corrected": "Meeting Minutes"}


def test_uncorrected_elements_have_null_corrections():
    _, doc = load(FIXTURES["T01"])
    for element in doc["result"]["pages"][0]["elements"]:
        assert element["corrected_text"] is None and element["final_text"] == element["text"]


def test_tables_as_cells_with_merges_and_source():
    _, doc = load(FIXTURES["T05"])
    table = doc["result"]["pages"][0]["elements"][1]
    assert table["text"].startswith("\\begin{tabular}")
    assert table["table"]["rows"] == FIXTURES["T05"].tables[0]
    assert table["table"]["columns"] == 5 and table["table"]["header_rows"] == 2
    assert {"row": 0, "column": 0, "row_span": 2, "column_span": 1} in table["table"]["merges"]
    assert {"row": 0, "column": 1, "row_span": 1, "column_span": 2} in table["table"]["merges"]
    assert {"row": 4, "column": 0, "row_span": 1, "column_span": 3} in table["table"]["merges"]


def test_unreadable_table_has_null_cells():
    job = job_of([page(0, [el("Table", "not a table")])], name="x.pdf")
    _, doc = load(Fixture("x", "x", job))
    assert doc["result"]["pages"][0]["elements"][0]["table"] is None


def test_formulas():
    _, doc = load(FIXTURES["T08"])
    formulas = [e for e in doc["result"]["pages"][0]["elements"] if e["type"] == "Formula"]
    assert [f["text"] for f in formulas] == FIXTURES["T08"].formulas
    assert formulas[0]["formula"] == {"latex": "x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}",
                                      "readable": "x = (−b ± √(b² − 4ac)) / (2a)"}


def test_pictures_name_their_file_and_label_generated_descriptions():
    _, doc = load(FIXTURES["T09"])
    (picture,) = [e for e in doc["result"]["pages"][0]["elements"] if e["type"] == "Picture"]
    assert picture["image"] == "page_001_figure_001.png" and "image_url" not in picture
    assert picture["description_generated"] is True and picture["description"].startswith("A diagram")
    assert doc["pictures_folder"] == "Extracted_Images"
    _, plant = load(FIXTURES["T10"])
    (bare,) = [e for e in plant["result"]["pages"][0]["elements"] if e["type"] == "Picture"]
    assert bare["description"] is None and bare["description_generated"] is False


def test_quality_indicators():
    _, doc = load(FIXTURES["T19"])
    quality = doc["quality"]
    assert quality["warnings"] == ["page 0: the image is blurred; some text may be missing"]
    assert quality["pages"] == [{"page": 1, "quality": "poor"}]
    assert quality["low_confidence_elements"] == [{"page": 1, "element": 0, "confidence": 0.41},
                                                  {"page": 1, "element": 2, "confidence": 0.38}]


def test_key_information_is_separate_and_ai_values_are_labelled():
    fixture = FIXTURES["T13"]
    _, doc = load(fixture)
    items = {i["key"]: i for i in doc["fields"]["items"]}
    number = items["invoice_number"]
    assert number["values"][0]["value"] == "INV-2026-0107" and number["original_values"][0]["value"] == "INV-2026-0107"
    assert all(v["ai_generated"] is False for i in items.values() for v in i["values"] + i["original_values"])
    job = json.loads(json.dumps(fixture.job))
    first = job["fields"]["items"][0]
    first["values"] = [{**first["values"][0], "source": "ai_inferred"}]
    data = build_json(job, fields=job["fields"])
    assert data["fields"]["items"][0]["values"][0]["ai_generated"] is True
    assert "fields" not in load(FIXTURES["T01"])[1]


def test_no_nan_or_infinity():
    job = job_of([page(0, [el("Text", "x", confidence=float("nan")), el("Text", "y", confidence=float("inf"))])],
                 name="n.pdf")
    job["result"]["pages"][0]["elements"][0]["bbox"]["xmin"] = float("-inf")
    data, doc = load(Fixture("n", "n", job))
    assert b"NaN" not in data and b"Infinity" not in data
    elements = doc["result"]["pages"][0]["elements"]
    assert elements[0]["confidence"] is None and elements[1]["confidence"] is None
    assert elements[0]["bbox"]["xmin"] is None


def test_job_is_not_changed():
    import copy
    import io

    fixture = FIXTURES["T20"]
    before = copy.deepcopy(fixture.job)
    write_export(ExportSource(job=fixture.job), "json", io.BytesIO())
    assert fixture.job == before
