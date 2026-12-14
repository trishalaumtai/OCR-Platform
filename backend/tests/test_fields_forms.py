"""Form fields and checkboxes (Priority 2 contract §B): the deterministic rules (services/fields/forms.py),
the reviewed view with checkbox corrections, ``PUT .../fields/corrections`` with ``checkboxes``, and the
exports (json, xlsx, csv, md, html, docx, plus the line helpers for the LaTeX export).

The checkbox strings are the exact ones the live OCR model returned for a synthetic form. All documents
here are synthetic (made-up people only)."""

from __future__ import annotations

import copy
import csv
import io
import json
import zipfile
from datetime import datetime, timezone

import pytest

from app.services.exports import ExportSource, export_filename, write_export
from app.services.exports.fields_export import checkbox_lines, form_lines
from app.services.fields import kept_corrections, reviewed_fields
from app.services.fields.forms import checkboxes, form_fields
from app.services.fields.rules import extract_fields

from .conftest import SAMPLE_BYTES, UserClient, follow
from .fakes.ocr_service import load_fixture_json, scenario_for_filename

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


def el(kind: str, text: str = "", **extra) -> dict:
    element = {
        "type": kind, "text": text, "bbox": {"xmin": 0.1, "ymin": 0.1, "xmax": 0.9, "ymax": 0.2},
        "description": "", "confidence": None, "image_url": None, "ocr_source": "nemotron-parse",
        "raw_type": None, "truncated": False,
    }
    element.update(extra)
    return element


def result_of(*pages: list[dict]) -> dict:
    return {"pages": [{"page_number": n, "elements": elements} for n, elements in enumerate(pages)]}


def texts(*lines: str) -> dict:
    """One page, one Text element per line."""
    return result_of([el("Text", line) for line in lines])


def boxes(result: dict) -> list[tuple[str | None, str, bool]]:
    return [(b["group"], b["label"], b["checked"]) for b in checkboxes(result)]


def pairs(result: dict) -> list[tuple[str, str]]:
    return [(f["label"], f["value"]) for f in form_fields(result)]


def table(*rows: str) -> str:
    return r"\begin{tabular}{|l|l|}\hline " + r" \\ \hline ".join(rows) + r" \\ \hline\end{tabular}"


# ── Checkboxes: the live OCR model's strings ─────────────────────────────────


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("☐ Female", [("Female", False)]),
        ("☐ Yes", [("Yes", False)]),
        ("☒ No", [("No", True)]),
        ("☑ I agree to the terms", [("I agree to the terms", True)]),
        ("[x] Email [ ] Phone", [("Email", True), ("Phone", False)]),
    ],
)
def test_live_ocr_strings(line, expected):
    found = checkboxes(texts(line))
    assert [(b["label"], b["checked"]) for b in found] == expected
    assert all(b["evidence"] == line and (b["page"], b["element"]) == (0, 0) for b in found)
    assert [b["id"] for b in found] == [f"c{n}" for n in range(1, len(found) + 1)]


def test_live_form_with_group_labels_as_separate_elements():
    # As returned for the synthetic form: group labels are elements of their own, and one ticked box
    # came back as a Picture with its label "Male" alone (so it cannot be read as a checkbox).
    result = result_of([
        el("Text", "Gender:"), el("Text", "☐ Female"), el("Picture"), el("Text", "Male"),
        el("Text", "Newsletter:"), el("Text", "[x] Email [ ] Phone"),
    ])
    assert boxes(result) == [("Gender", "Female", False), ("Newsletter", "Email", True), ("Newsletter", "Phone", False)]
    assert [b["element"] for b in checkboxes(result)] == [1, 5, 5]


@pytest.mark.parametrize(
    ("unchecked", "checked"),
    [("☐", "☑"), ("□", "☒"), ("▢", "✓"), ("❏", "✔"), ("[ ]", "✗"), ("( )", "✘"), ("[]", "⊠"), ("☐", "■"),
     ("☐", "[x]"), ("☐", "[X]"), ("☐", "[✓]"), ("☐", "(x)")],
)
def test_every_glyph(unchecked, checked):
    assert boxes(texts(f"{unchecked} Tidak {checked} Ya")) == [(None, "Tidak", False), (None, "Ya", True)]


def test_group_written_before_the_boxes_on_the_same_line_in_malay():
    assert boxes(texts("Jantina: ☐ Lelaki ☒ Perempuan")) == [("Jantina", "Lelaki", False), ("Jantina", "Perempuan", True)]
    assert boxes(texts("Jantina:", "☒ Lelaki", "☐ Perempuan")) == [("Jantina", "Lelaki", True),
                                                                   ("Jantina", "Perempuan", False)]


def test_group_and_options_in_one_element():
    result = result_of([el("Text", "Membership type:\n[x] Student\n[ ] Staff")])
    assert boxes(result) == [("Membership type", "Student", True), ("Membership type", "Staff", False)]


def test_label_written_before_its_box():
    assert boxes(texts("I agree ☒")) == [(None, "I agree", True)]
    assert boxes(texts("Yes ☐ No ☒")) == [(None, "Yes", False), (None, "No", True)]
    assert boxes(texts("Bersetuju: Ya ☒ Tidak ☐")) == [("Bersetuju", "Ya", True), ("Bersetuju", "Tidak", False)]


@pytest.mark.parametrize(
    "lines",
    [
        ("Gender:", "Please tick one box only", "☐ Female"),  # a text line between: not its group
        ("Gender", "☐ Female"),  # no colon
        ("Please state your gender in the box below:", "☐ Female"),  # more than 6 words
        ("Gender:", "a", "b", "c", "d", "☐ Female"),  # further than 4 elements
    ],
)
def test_no_group_when_the_label_line_does_not_qualify(lines):
    assert boxes(texts(*lines)) == [(None, "Female", False)]


def test_group_never_comes_from_another_page():
    assert boxes(result_of([el("Text", "Gender:")], [el("Text", "☐ Female")])) == [(None, "Female", False)]


def test_checkboxes_between_a_group_and_its_box_are_skipped():
    assert boxes(texts("Parking needed:", "☐ Yes", "☒ No")) == [("Parking needed", "Yes", False),
                                                               ("Parking needed", "No", True)]


def test_table_cells_are_scanned_and_the_row_label_is_the_group():
    result = result_of([el("Table", table(r"Gender & ☐ Male ☒ Female", r"Newsletter: & [x] Email"))])
    assert boxes(result) == [("Gender", "Male", False), ("Gender", "Female", True), ("Newsletter", "Email", True)]
    assert all(b["evidence"] in ("☐ Male ☒ Female", "[x] Email") for b in checkboxes(result))


@pytest.mark.parametrize(
    "line",
    ["f(x) = 2", "Total (incl. tax)", "Array a[ ] is empty", "Gender:", "", "☐", "[x]", "No boxes here at all."],
)
def test_text_without_boxes_finds_nothing(line):
    assert checkboxes(texts(line)) == []


def test_pictures_and_formulas_are_not_read():
    result = result_of([el("Picture", "☒ Inside a picture", description="☒ Yes"), el("Formula", r"\square x")])
    assert checkboxes(result) == []


def test_limits():
    result = texts(*["☒ " + "x" * 400] + ["☐ Option"] * 400)
    found = checkboxes(result)
    assert len(found) == 300 and len(found[0]["label"]) == 200 and len(found[0]["evidence"]) == 300
    long_group = "G" * 130 + ":"
    assert len(checkboxes(texts(f"{long_group} ☐ A"))[0]["group"]) == 120


# ── Form fields ───────────────────────────────────────────────────────────────


def test_labelled_lines_in_reading_order():
    result = result_of(
        [el("Title", "Borang: Permohonan"), el("Text", "Name: Ali bin Contoh\nNo. K/P: 900101-14-5678"),
         el("Text", "1. Alamat: No. 8, Jalan Contoh 4"), el("Caption", "Rajah 1: Peta")],
        [el("Text", "Tarikh: 14/12/2026"), el("Text", "Footer: x", raw_type="Page-footer")],
    )
    found = form_fields(result)
    assert [(f["label"], f["value"], f["page"], f["element"]) for f in found] == [
        ("Name", "Ali bin Contoh", 0, 1), ("No. K/P", "900101-14-5678", 0, 1),
        ("Alamat", "No. 8, Jalan Contoh 4", 0, 2), ("Tarikh", "14/12/2026", 1, 0),
    ]
    assert [f["id"] for f in found] == ["f1", "f2", "f3", "f4"]
    assert found[2]["evidence"] == "1. Alamat: No. 8, Jalan Contoh 4"


@pytest.mark.parametrize(
    "line",
    [
        "Name:",  # no value
        "Name: ________",  # a blank to fill in
        "Name: ....",
        "One two three four five six seven eight nine: value",  # label over 8 words
        "A" * 61 + ": value",  # label over 60 characters
        "Meeting at 10:30 today",
        "See https://example.com",
        "Ratio 3:1",
        "12: 30",  # no letter in the label
        "Gender: ☐ Male ☒ Female",  # a checkbox line
    ],
)
def test_lines_that_are_not_form_fields(line):
    assert form_fields(texts(line)) == []


def test_name_without_space_after_colon_is_kept():
    assert pairs(texts("Nama:Ali bin Contoh")) == [("Nama", "Ali bin Contoh")]


def test_two_cell_table_rows():
    result = result_of([el("Table", table("Nama: & Ali bin Contoh", "No. Telefon & 012-345 6789", "Kosong & "))])
    found = form_fields(result)
    assert [(f["label"], f["value"]) for f in found] == [("Nama", "Ali bin Contoh"), ("No. Telefon", "012-345 6789")]
    assert found[0]["evidence"] == "Nama: | Ali bin Contoh"


def test_duplicates_are_dropped_and_at_most_300():
    assert pairs(texts("Name: Ali", "name:  ali", "Name: Siti")) == [("Name", "Ali"), ("Name", "Siti")]
    many = texts(*[f"Field {n}: value {n}" for n in range(400)])
    found = form_fields(many)
    assert len(found) == 300 and found[-1]["id"] == "f300"
    long = form_fields(texts("Catatan: " + "y" * 600))[0]
    assert len(long["value"]) == 500 and len(long["evidence"]) == 300


# ── In the key information ────────────────────────────────────────────────────


def extract(result: dict, category: str) -> dict:
    return extract_fields({"result": result, "corrections": {}}, category, [], now=NOW)


@pytest.mark.parametrize("category", ["application_form", "government_form", "general"])
def test_form_categories_have_form_fields(category):
    fields = extract(texts("Name: Ali bin Contoh"), category)
    assert fields["form_fields"] == [{"id": "f1", "label": "Name", "value": "Ali bin Contoh", "page": 0, "element": 0,
                                      "evidence": "Name: Ali bin Contoh"}]


@pytest.mark.parametrize("category", ["invoice", "receipt", "purchase_order", "financial", "custom"])
def test_other_categories_have_no_form_fields_but_do_have_checkboxes(category):
    fields = extract(texts("Name: Ali bin Contoh", "☒ Paid"), category)
    assert fields["form_fields"] is None
    assert [b["label"] for b in fields["checkboxes"]] == ["Paid"]


def test_nothing_found():
    fields = extract(texts("Just a sentence with no label."), "application_form")
    assert fields["form_fields"] == [] and fields["checkboxes"] is None
    empty = extract({"pages": []}, "general")
    assert empty["form_fields"] == [] and empty["checkboxes"] is None


def test_checkbox_fixture():
    job = {"result": load_fixture_json("checkbox_form"), "corrections": {}}
    fields = extract_fields(job, "application_form", [], now=NOW)
    assert [(b["id"], b["group"], b["label"], b["checked"]) for b in fields["checkboxes"]] == [
        ("c1", "Gender", "Female", False),
        ("c2", "Newsletter", "Email", True),
        ("c3", "Newsletter", "Phone", False),
        ("c4", "Parking needed", "Yes", False),
        ("c5", "Parking needed", "No", True),
        ("c6", None, "I agree to the terms", True),
    ]
    assert ("Name", "Ali bin Contoh") in [(f["label"], f["value"]) for f in fields["form_fields"]]
    # The ticked box returned as a picture: its label is plain text and is never guessed to be ticked.
    assert "Male" not in [b["label"] for b in fields["checkboxes"]]
    selected = next(i for i in fields["items"] if i["key"] == "selected_answers")
    assert [v["value"] for v in selected["values"]] == ["Email", "No", "I agree to the terms"]


@pytest.mark.parametrize("scenario", ["checkbox_form", "application_form", "invoice", "receipt", "table", "standard"])
@pytest.mark.parametrize("category", ["general", "application_form", "invoice"])
def test_nothing_is_invented_and_the_result_is_deterministic(scenario, category):
    job = {"result": load_fixture_json(scenario), "corrections": {}}
    before = copy.deepcopy(job)
    fields = extract_fields(job, category, [], now=NOW)
    assert job == before and extract_fields(job, category, [], now=NOW) == fields
    pages = {p["page_number"]: p for p in job["result"]["pages"]}
    for entry in (fields["form_fields"] or []) + (fields["checkboxes"] or []):
        text = pages[entry["page"]]["elements"][entry["element"]]["text"]
        assert entry["evidence"].replace(" | ", "").replace(" ", "") in text.replace("&", "").replace(" ", "")
        assert entry["label"].replace(" ", "") in entry["evidence"].replace(" ", "")
        if "value" in entry:
            assert entry["value"] in entry["evidence"]


def test_text_corrections_are_used():
    result = texts("☐ Yes")
    fields = extract_fields({"result": result, "corrections": {"0:0": "☒ Yes"}}, "general", [], now=NOW)
    assert fields["checkboxes"][0]["checked"] is True


# ── Reviewed view and corrections ─────────────────────────────────────────────


def stored_fields() -> dict:
    return extract(texts("Name: Ali bin Contoh", "Gender:", "☐ Male", "☒ Female"), "application_form")


def test_reviewed_checkboxes():
    fields = stored_fields()
    job = {"fields": fields, "field_corrections": {"checkboxes": {"c1": {"checked": True}, "c9": {"checked": True}}}}
    reviewed = reviewed_fields(job)
    assert [(b["id"], b["checked"], b["original_checked"], b["corrected"]) for b in reviewed["checkboxes"]] == [
        ("c1", True, False, True), ("c2", True, True, False),
    ]
    assert reviewed["form_fields"] == fields["form_fields"]
    assert fields["checkboxes"][0]["checked"] is False  # the rule output is never changed
    plain = reviewed_fields({"fields": fields})
    assert [b["corrected"] for b in plain["checkboxes"]] == [False, False]


def test_older_key_information_without_the_new_keys_reads_as_null():
    fields = stored_fields()
    del fields["form_fields"], fields["checkboxes"]
    reviewed = reviewed_fields({"fields": fields, "field_corrections": {"checkboxes": {"c1": {"checked": True}}}})
    assert reviewed["form_fields"] is None and reviewed["checkboxes"] is None
    from app.schemas.platform import ReviewedFields

    assert ReviewedFields.model_validate(reviewed).form_fields is None


def test_kept_corrections_keep_ticks_of_the_same_boxes_only():
    old = stored_fields()
    ticks = {"checkboxes": {"c1": {"checked": True}, "c2": {"checked": False}}}
    assert kept_corrections(ticks, old, old) == ticks
    # The text was corrected: "☐ Male" became "☐ Other"; c1 is now another box, c2 is unchanged.
    new = extract(texts("Name: Ali bin Contoh", "Gender:", "☐ Other", "☒ Female"), "application_form")
    assert kept_corrections(ticks, new, old) == {"checkboxes": {"c2": {"checked": False}}}
    none = extract(texts("Name: Ali"), "application_form")
    assert kept_corrections(ticks, none, old) == {}


# ── API ───────────────────────────────────────────────────────────────────────


def checkbox_job(client, category="application_form") -> dict:
    form = {"goal": "key_information", "field_category": category}
    file = ("checkbox_form-scan.pdf", SAMPLE_BYTES["pdf"], "application/pdf")
    response = follow(client, client.post("/api/ocr/process", files={"document": file}, data=form))
    assert response.status_code == 200, response.text
    return response.json()


def put(client, job_id: str, corrections: dict):
    return client.put(f"/api/ocr/jobs/{job_id}/fields/corrections", json={"corrections": corrections})


def test_scenario_keyword():
    assert scenario_for_filename("checkbox_form-scan.pdf") == "checkbox_form"
    assert scenario_for_filename("Checkbox-Form.png") == "checkbox_form"


def test_api_shapes(client):
    body = checkbox_job(client)
    fields = body["fields"]
    assert fields["form_fields"][0] == {"id": "f1", "label": "Name", "value": "Ali bin Contoh", "page": 0,
                                        "element": 1, "evidence": "Name: Ali bin Contoh"}
    assert fields["checkboxes"][0] == {"id": "c1", "label": "Female", "group": "Gender", "checked": False, "page": 0,
                                       "element": 3, "evidence": "☐ Female", "corrected": False,
                                       "original_checked": False}
    assert client.get(f"/api/ocr/jobs/{body['job_id']}").json()["fields"] == fields


def test_checkbox_corrections(client):
    job_id = checkbox_job(client)["job_id"]
    value = {"value": "Siti", "normalized": None, "page": None, "element": None, "evidence": None, "source": "user"}
    corrections = {"applicant_name": {"values": [value]}, "checkboxes": {"c1": {"checked": True}, "c5": {"checked": False}}}
    response = put(client, job_id, corrections)
    assert response.status_code == 200, response.text
    by_id = {b["id"]: b for b in response.json()["checkboxes"]}
    assert (by_id["c1"]["checked"], by_id["c1"]["original_checked"], by_id["c1"]["corrected"]) == (True, False, True)
    assert (by_id["c5"]["checked"], by_id["c5"]["original_checked"], by_id["c5"]["corrected"]) == (False, True, True)
    assert not by_id["c2"]["corrected"]
    assert response.json()["items"][0]["values"][0]["value"] == "Siti"  # the other corrections are kept
    assert client.get(f"/api/ocr/jobs/{job_id}").json()["fields"] == response.json()
    # Extracting again keeps the ticks of boxes that are still the same.
    again = client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={"category": "application_form"})
    assert again.status_code == 200
    assert {b["id"]: b["checked"] for b in again.json()["checkboxes"]}["c1"] is True
    # A new map replaces the old one.
    reset = put(client, job_id, {}).json()
    assert not any(b["corrected"] for b in reset["checkboxes"])
    assert put(client, job_id, {"checkboxes": {}}).status_code == 200


@pytest.mark.parametrize(
    "corrections",
    [
        {"checkboxes": {"c99": {"checked": True}}},
        {"checkboxes": {"f1": {"checked": True}}},  # form fields are read-only
        {"checkboxes": {"c1": {"checked": "yes"}}},
        {"checkboxes": {"c1": {"checked": 1}}},
        {"checkboxes": {"c1": {}}},
        {"checkboxes": {"c1": {"checked": True, "label": "x"}}},
        {"checkboxes": {"values": []}},
        {"checkboxes": {"rows": []}},
        {"form_fields": {"values": []}},
    ],
)
def test_invalid_checkbox_corrections(client, corrections):
    job_id = checkbox_job(client)["job_id"]
    response = put(client, job_id, corrections)
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"


def test_checkbox_corrections_on_a_document_without_boxes(client):
    form = {"goal": "key_information", "field_category": "invoice"}
    file = ("keyinfo-invoice.pdf", SAMPLE_BYTES["pdf"], "application/pdf")
    body = follow(client, client.post("/api/ocr/process", files={"document": file}, data=form)).json()
    assert body["fields"]["checkboxes"] is None and body["fields"]["form_fields"] is None
    response = put(client, body["job_id"], {"checkboxes": {"c1": {"checked": True}}})
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"


def test_checkbox_corrections_need_ownership(client):
    job_id = checkbox_job(client)["job_id"]
    with UserClient(client.app) as mallory:
        response = put(mallory, job_id, {"checkboxes": {"c1": {"checked": True}}})
        assert response.status_code == 404 and response.json()["error"]["code"] == "job_not_found"


def test_a_stored_job_from_before_still_loads(client):
    import asyncio

    body = checkbox_job(client)
    store = client.app.state.store
    job = asyncio.run(store.get_job(body["job_id"]))
    fields = {k: v for k, v in job["fields"].items() if k not in ("form_fields", "checkboxes")}
    assert asyncio.run(store.save_fields(body["job_id"], owner=job["owner"], changes={"fields": fields}))
    loaded = client.get(f"/api/ocr/jobs/{body['job_id']}").json()["fields"]
    assert loaded["form_fields"] is None and loaded["checkboxes"] is None and loaded["items"]
    response = put(client, body["job_id"], {"checkboxes": {"c1": {"checked": True}}})
    assert response.status_code == 422


# ── Exports ───────────────────────────────────────────────────────────────────


def forms_job(*, corrected: bool = True) -> dict:
    result = result_of([
        el("Title", "Borang"), el("Text", "Name: Ali bin Contoh\nIC No: 900101-14-5678"),
        el("Text", "Gender:"), el("Text", "☐ Male"), el("Text", "☒ Female"), el("Text", "Declaration"), el("Text", "☑ =1+1 agree"),
    ])
    result.update({"document_name": "borang.pdf", "page_count": 1})
    job = {
        "id": "job-forms", "owner": "owner-secret", "status": "done", "goal": "key_information", "options": {},
        "corrections": {}, "result": result,
        "file": {"name": "borang.pdf", "content_type": "application/pdf", "detected_format": "pdf"},
    }
    job["fields"] = extract_fields(job, "application_form", [], now=NOW)
    if corrected:
        job["field_corrections"] = {"checkboxes": {"c1": {"checked": True}}}
    return job


def export(job, fmt, language="en"):
    out = io.BytesIO()
    info = write_export(ExportSource(job=job, crops={}, language=language), fmt, out)
    return out.getvalue(), info


def read_csv(data: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def test_line_helpers_for_the_other_exports():
    fields = reviewed_fields(forms_job())
    assert form_lines(fields, "en") == ["Name: Ali bin Contoh", "IC No: 900101-14-5678"]
    assert checkbox_lines(fields, "ms") == ["Gender: ☒ Male", "Gender: ☒ Female", "☒ =1+1 agree"]
    assert form_lines(None) == [] and checkbox_lines({"checkboxes": None}) == []


def test_json_has_both_lists():
    data = json.loads(export(forms_job(), "json")[0])
    assert data["fields"]["form_fields"][0]["label"] == "Name"
    assert data["fields"]["checkboxes"][0]["checked"] is True and data["fields"]["checkboxes"][0]["original_checked"] is False
    assert "owner-secret" not in json.dumps(data)


@pytest.mark.parametrize(
    ("language", "form_header", "box_header", "yes", "no"),
    [("en", ["Label", "Value", "Page", "Evidence"], ["Group", "Label", "Ticked", "Page", "Corrected"], "Yes", "No"),
     ("ms", ["Label", "Nilai", "Halaman", "Bukti"], ["Kumpulan", "Label", "Ditanda", "Halaman", "Diperbetulkan"], "Ya",
      "Tidak")],
)
def test_csv_zip(language, form_header, box_header, yes, no):
    job = forms_job()
    data, info = export(job, "csv", language)
    assert info.filename == export_filename(job, "csv") == "borang-ocr-key-information.zip"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        # Members carry the document name (no table in this form, so no table CSVs).
        assert archive.namelist() == ["borang-ocr-key-information.csv", "borang-ocr-form-fields.csv",
                                      "borang-ocr-checkboxes.csv"]
        forms = read_csv(archive.read("borang-ocr-form-fields.csv"))
        boxes_csv = read_csv(archive.read("borang-ocr-checkboxes.csv"))
    assert forms[0] == form_header and forms[1] == ["Name", "Ali bin Contoh", "1", "Name: Ali bin Contoh"]
    assert boxes_csv[0] == box_header
    assert boxes_csv[1] == ["Gender", "Male", yes, "1", yes]  # corrected to ticked
    assert boxes_csv[2] == ["Gender", "Female", yes, "1", no]
    assert boxes_csv[3][1] == "'=1+1 agree"  # formula guard


def test_csv_stays_one_file_without_form_fields_or_checkboxes():
    job = forms_job(corrected=False)
    job["fields"]["form_fields"] = []
    job["fields"]["checkboxes"] = None
    data, info = export(job, "csv")
    assert info.filename == "borang-ocr-key-information.csv" and data.startswith(b"\xef\xbb\xbf")


def test_xlsx_sheets():
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(export(forms_job(), "xlsx")[0]))
    assert wb.sheetnames == ["Contents", "Key information", "Form fields", "Checkboxes"]
    assert [c.value for c in wb["Form fields"][1]] == ["Label", "Value", "Page", "Evidence"]
    rows = [[c.value for c in r] for r in wb["Checkboxes"].iter_rows()]
    assert rows[0] == ["Group", "Label", "Ticked", "Page", "Corrected"]
    assert rows[1] == ["Gender", "Male", "Yes", 1, "Yes"] and rows[2] == ["Gender", "Female", "Yes", 1, "No"]
    assert rows[3][1] == "=1+1 agree" and wb["Checkboxes"]["B4"].data_type == "s"
    assert "A tick the OCR could not read may be missing." in rows[-1][0]
    malay = load_workbook(io.BytesIO(export(forms_job(), "xlsx", "ms")[0]))
    assert malay.sheetnames == ["Kandungan", "Maklumat penting", "Medan borang", "Kotak semak"]
    assert [c.value for c in malay["Kotak semak"][2]][2] == "Ya"


def test_markdown_sections():
    text = export(forms_job(), "md")[0].decode()
    assert "### Form fields" in text and "| Name | Ali bin Contoh | 1 | Name: Ali bin Contoh |" in text
    assert "### Checkboxes" in text and "| Gender | Male | ☒ Ticked | 1 | Yes |" in text
    assert "*Read from the recognised text. A tick the OCR could not read may be missing.*" in text
    assert text.index("### Checkboxes") < text.index("# Borang")
    malay = export(forms_job(), "md", "ms")[0].decode()
    assert "### Medan borang" in malay and "### Kotak semak" in malay and "☒ Ditanda" in malay


def test_html_sections_write_the_state_as_words():
    html = export(forms_job(), "html")[0].decode()
    assert "Form fields</h3>" in html and "Checkboxes</h3>" in html
    assert '<span aria-hidden="true">☐</span> <span lang="en">Not ticked</span>' not in html  # c1 corrected
    assert '<span aria-hidden="true">☒</span> <span lang="en">Ticked</span>' in html
    assert "A tick the OCR could not read may be missing." in html
    assert html.index("Checkboxes</h3>") < html.index('class="page"')
    job = forms_job(corrected=False)
    assert "Not ticked</span>" in export(job, "html")[0].decode()
    assert "Tidak ditanda</span>" in export(job, "html", "ms")[0].decode()


def test_docx_sections():
    from docx import Document

    doc = Document(io.BytesIO(export(forms_job(corrected=False), "docx")[0]))
    paragraphs = [(p.style.name, p.text) for p in doc.paragraphs]
    assert ("Heading 2", "Form fields") in paragraphs and ("Heading 2", "Checkboxes") in paragraphs
    assert any(text.startswith("Read from the recognised text.") for _, text in paragraphs)
    cells = [[c.text for c in row.cells] for t in doc.tables for row in t.rows]
    assert ["Group", "Label", "State", "Page", "Corrected"] in cells
    assert ["Gender", "Male", "☐ Not ticked", "1", "No"] in cells
    assert ["Name", "Ali bin Contoh", "1", "Name: Ali bin Contoh"] in cells


def test_exports_without_the_new_keys_are_unchanged():
    job = forms_job(corrected=False)
    del job["fields"]["form_fields"], job["fields"]["checkboxes"]
    assert "Form fields" not in export(job, "md")[0].decode()
    assert export(job, "csv")[1].filename == "borang-ocr-key-information.csv"
