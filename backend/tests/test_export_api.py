"""Single-document downloads (GET /api/ocr/jobs/{job_id}/export), the ``exports`` list in a finished
result, and the six-goal catalogue. Files come from the real exporters (services/exports) fed by
the fake OCR service's fixtures."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from urllib.parse import quote

import pytest

from app.main import create_app
from app.services import exports
from app.services.export_support import content_disposition

from .conftest import SAMPLE_BYTES, UserClient, follow, make_settings

FORMATS = ["docx", "pdf", "xlsx", "txt", "md", "csv", "json", "html", "tex", "jsonl", "images"]
# Formats a document with text and a table (no pictures) can be downloaded in.
DOCUMENT_FORMATS = [f for f in FORMATS if f != "images"]


def upload(client, name="scan-table.pdf", goal="editable_copy", **form):
    kind = name.rsplit(".", 1)[-1].lower()
    data = SAMPLE_BYTES["pdf" if kind == "pdf" else "png"]
    response = follow(client, client.post(
        "/api/ocr/process", files={"document": (name, data, "application/octet-stream")}, data={"goal": goal, **form}
    ))
    return response


def done(client, name="scan-table.pdf", goal="editable_copy") -> dict:
    response = upload(client, name, goal)
    assert response.status_code == 200, response.text
    return response.json()


def export(client, job_id, fmt, **params):
    return client.get(f"/api/ocr/jobs/{job_id}/export", params={"format": fmt, **params})


def error_of(response):
    return response.status_code, response.json()["error"]["code"]


# ── the exports list in a finished result ─────────────────────────────────────


def test_finished_result_lists_every_format(client):
    body = done(client, "scan-table.pdf")
    assert [e["format"] for e in body["exports"]] == FORMATS == list(exports.FORMATS)
    table = {e["format"]: e for e in body["exports"]}
    assert table["xlsx"] == {"format": "xlsx", "available": True, "reason": None}
    # Reopening the job gives the same list.
    assert client.get(f"/api/ocr/jobs/{body['job_id']}").json()["exports"] == body["exports"]


def test_formats_without_tables_are_unavailable_with_a_reason(client):
    body = done(client, "plain.pdf")  # the standard fixture: text, no table
    by_format = {e["format"]: e for e in body["exports"]}
    assert by_format["xlsx"]["available"] is False and by_format["xlsx"]["reason"] == "no_tables"
    assert by_format["csv"]["reason"] == "no_tables"
    assert by_format["docx"]["available"] is True and by_format["txt"]["available"] is True


# ── a real file for each format ───────────────────────────────────────────────


@pytest.mark.parametrize("fmt", DOCUMENT_FORMATS)
def test_each_format_downloads_a_real_file(client, fmt):
    job = done(client, "scan-table.pdf")
    response = export(client, job["job_id"], fmt)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;") and "filename*=UTF-8''" in disposition
    content = response.content
    assert content
    if fmt == "docx":
        import docx

        text = "\n".join(p.text for p in docx.Document(io.BytesIO(content)).paragraphs)
        tables = docx.Document(io.BytesIO(content)).tables
        assert "Classroom Supplies Order" in text and tables
    elif fmt == "xlsx":
        import openpyxl

        book = openpyxl.load_workbook(io.BytesIO(content))
        values = {cell.value for sheet in book.worksheets for row in sheet.iter_rows() for cell in row}
        assert "Notebook" in values
    elif fmt == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        assert len(reader.pages) == 1
        assert "Notebook" in reader.pages[0].extract_text()
    elif fmt == "json":
        assert json.loads(content)
    elif fmt == "jsonl":
        assert response.headers["content-type"].startswith("application/x-ndjson")
        records = [json.loads(line) for line in content.decode("utf-8").splitlines()]
        assert records[0]["record"] == "document" and records[0]["document"]["job_id"] == job["job_id"]
        assert any(r.get("kind") == "table" and "Notebook" in r["text"] for r in records[1:])
    elif fmt == "csv":
        rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        assert ["Notebook", "12", "2.50"] in rows
    else:
        text = content.decode("utf-8")
        assert "Classroom Supplies Order" in text
        if fmt == "html":
            assert "<html" in text.lower()
        if fmt == "tex":
            assert response.headers["content-type"].startswith("application/x-tex")
            assert "\\documentclass" in text and text.rstrip().endswith("\\end{document}")


def test_images_download_for_one_document(client, fake_ocr):
    job = done(client, "scan-pictures.png")
    assert {e["format"]: e for e in job["exports"]}["images"] == {"format": "images", "available": True, "reason": None}
    response = export(client, job["job_id"], "images")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "-ocr-images.zip" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
    assert "descriptions.txt" in names and any(n.endswith(".png") for n in names)
    assert fake_ocr.media_requests
    # Without pictures: 422 with the reason.
    plain = done(client, "plain.pdf")
    assert {e["format"]: e for e in plain["exports"]}["images"]["reason"] == "no_images"
    missing = export(client, plain["job_id"], "images")
    assert error_of(missing) == (422, "export_unavailable")
    assert missing.json()["error"]["details"] == {"format": "images", "reason": "no_images"}


def test_one_table_as_csv(client):
    job = done(client, "scan-table.pdf")
    response = export(client, job["job_id"], "csv", table=1)
    assert response.status_code == 200
    assert "Notebook" in response.content.decode("utf-8-sig")
    missing = export(client, job["job_id"], "csv", table=2)
    assert error_of(missing) == (422, "export_unavailable")
    assert missing.json()["error"]["details"]["reason"] == "table_not_found"
    assert error_of(export(client, job["job_id"], "docx", table=1)) == (422, "invalid_request")


def test_corrections_are_in_the_download(client):
    job = done(client, "plain.pdf")
    assert client.put(f"/api/ocr/jobs/{job['job_id']}/corrections",
                      json={"corrections": {"0:0": "Corrected heading"}}).status_code == 204
    text = export(client, job["job_id"], "txt").content.decode("utf-8")
    assert "Corrected heading" in text and "Community Library Annual Notice" not in text


def test_non_ascii_file_name_uses_rfc5987(client):
    job = done(client, "résumé-table.pdf")
    disposition = export(client, job["job_id"], "txt").headers["content-disposition"]
    assert "filename*=UTF-8''" in disposition and quote("é") in disposition
    fallback = disposition.split('filename="', 1)[1].split('"', 1)[0]
    assert fallback.isascii()


def test_content_disposition_never_breaks_the_header():
    header = content_disposition('evil"\r\nX-Injected: 1.txt')
    assert "\r" not in header and "\n" not in header
    assert header.count('"') == 2


def test_scratch_file_is_deleted_after_the_download(client):
    job = done(client, "scan-table.pdf")
    assert export(client, job["job_id"], "docx").status_code == 200
    assert list(client.app.state.export_files.tmp.iterdir()) == []


# ── errors ────────────────────────────────────────────────────────────────────


def test_other_users_and_unknown_jobs_are_404(client):
    job = done(client, "scan-table.pdf")
    with UserClient(client.app) as stranger:
        assert error_of(export(stranger, job["job_id"], "txt")) == (404, "job_not_found")
    assert error_of(export(client, "no-such-job", "txt")) == (404, "job_not_found")


def test_unfinished_job_is_409(client):
    started = upload(client, "long_document.pdf")  # a background job at the (fake) service
    assert started.status_code == 202
    assert error_of(export(client, started.json()["job_id"], "txt")) == (409, "job_not_done")


def test_unavailable_format_is_422_with_reason(client):
    job = done(client, "plain.pdf")
    response = export(client, job["job_id"], "xlsx")
    assert error_of(response) == (422, "export_unavailable")
    assert response.json()["error"]["details"] == {"format": "xlsx", "reason": "no_tables"}


@pytest.mark.parametrize("fmt", ["exe", "IMAGES", "DOCX", "", "latex", "ndjson"])
def test_invalid_format(client, fmt):
    job = done(client, "plain.pdf")
    assert error_of(export(client, job["job_id"], fmt)) == (422, "invalid_export_format")


def test_rate_limit():
    with UserClient(create_app(make_settings(export_rate_limit_per_minute=2))) as client:
        job = done(client, "plain.pdf")
        assert export(client, job["job_id"], "txt").status_code == 200
        assert export(client, job["job_id"], "md").status_code == 200
        response = export(client, job["job_id"], "txt")
        assert error_of(response) == (429, "rate_limited")
        assert int(response.headers["retry-after"]) >= 1
        # Per user: someone else can still download.
        with UserClient(client.app) as other:
            other_job = done(other, "plain.pdf")
            assert export(other, other_job["job_id"], "txt").status_code == 200


# ── picture crops are fetched only when the format uses them ─────────────────


def test_exports_use_the_copied_pictures(client, fake_ocr):
    job = done(client, "scan-pictures.png", goal="editable_copy")
    urls = [e["image_url"] for p in job["result"]["pages"] for e in p["elements"] if e["image_url"]]
    assert urls
    assert sorted(fake_ocr.media_requests) == sorted(set(urls))  # copied when the job finished
    fake_ocr.media_requests.clear()
    fake_ocr.results.clear()  # the OCR service has forgotten the job (OCR_JOB_TTL_SECONDS)
    assert export(client, job["job_id"], "txt").status_code == 200
    response = export(client, job["job_id"], "docx")
    assert response.status_code == 200
    assert fake_ocr.media_requests == []  # every picture came from the platform's copy
    import docx

    assert len(docx.Document(io.BytesIO(response.content)).inline_shapes) == len(urls)


def test_missing_crops_do_not_stop_the_download(client, fake_ocr, monkeypatch):
    from app.services import document_processing

    async def copy_nothing(*args, **kwargs):
        return 0

    monkeypatch.setattr(document_processing, "copy_pictures", copy_nothing)  # pictures never copied
    job = done(client, "scan-pictures.png", goal="editable_copy")
    fake_ocr.media_requests.clear()
    fake_ocr.results.clear()  # the service no longer has the crops: every fetch answers 404
    response = export(client, job["job_id"], "html")
    assert response.status_code == 200 and fake_ocr.media_requests


# ── goals ─────────────────────────────────────────────────────────────────────


def test_goal_catalogue(client):
    body = client.get("/api/ocr/options").json()
    goals = body["goals"]
    assert [g["id"] for g in goals] == [
        "editable_copy", "text_only", "searchable_pdf", "tables"
    ]
    assert body["default_goal"] == "editable_copy"
    by_id = {g["id"]: g for g in goals}
    assert all(g["available"] for g in goals)
    assert all(g["unavailable_reason"] is None for g in goals)
    assert "key_information" not in by_id and "accessible" not in by_id  # no longer offered (2026-12-14)
    assert by_id["editable_copy"]["label"] == "Editable document"
    assert by_id["searchable_pdf"]["export_formats"] == ["pdf"]
    assert by_id["tables"]["export_formats"] == ["xlsx", "csv", "json"]


def test_key_information_upload_is_accepted(client, fake_ocr):
    response = upload(client, "a.pdf", goal="key_information")
    assert response.status_code in (200, 202)
    assert client.get("/api/ocr/jobs").json()[0]["goal"] == "key_information"


def test_key_information_batch_is_accepted(client):
    response = client.post("/api/ocr/batches", json={"goal": "key_information", "planned_documents": 1})
    assert response.status_code == 201


def test_searchable_pdf_goal_processes(client, fake_ocr):
    body = done(client, "scan.pdf", goal="searchable_pdf")
    assert body["goal"] == "searchable_pdf"
    assert fake_ocr.received[0].params["include_crops"] == "false"
    assert export(client, body["job_id"], "pdf").status_code == 200


def test_labels_follow_the_requested_language(client):
    job = done(client, "plain.pdf")
    english = export(client, job["job_id"], "html").content.decode("utf-8")
    malay = export(client, job["job_id"], "html", language="ms").content.decode("utf-8")
    assert "Page 1 of" in english and "Halaman 1 daripada" not in english
    assert "Halaman 1 daripada" in malay and "Page 1 of" not in malay
    assert export(client, job["job_id"], "html", language="fr").status_code == 422
