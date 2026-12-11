"""Baseline privacy (docs/PRIVACY_AND_SECURITY.md): nothing personal in the logs, the assistant only
gets document text after an explicit opt-in, private answers are never cached, and the facts the
privacy notice shows come from the configuration. Synthetic sentinels only; no real OCR or model."""

from __future__ import annotations

import json
import logging
import time
from urllib.parse import urlsplit

import pytest

from app.main import create_app
from app.services.identity import SESSION_COOKIE
from app.services.media import parse_image_url

from .conftest import SAMPLE_BYTES, UserClient, make_pdf, make_settings, run_sql
from .test_assistant import ScriptedOllama, live_app

FILENAME = "PRIVATE_FILENAME_SENTINEL_92841.pdf"
# The fake OCR service fails a document whose name says "failure" (tests/fakes/ocr_service.py).
FAILING_FILENAME = "PRIVATE_FILENAME_SENTINEL_failure.pdf"
OCR_TEXT = "PRIVATE_OCR_TEXT_SENTINEL_58327"
CHAT = "PRIVATE_CHAT_SENTINEL_41702"
SECRET = "SECRET_TOKEN_SENTINEL_61923"

_formatter = logging.Formatter()


def everything_logged(records: list[logging.LogRecord]) -> str:
    """Every message, every structured field and every traceback, as one string."""
    parts = []
    for record in records:
        parts.append(record.getMessage())
        parts.extend(f"{key}={value!r}" for key, value in vars(record).items() if key not in ("msg", "args"))
        if record.exc_info:
            parts.append(_formatter.formatException(record.exc_info))
    return "\n".join(parts)


# ── Logs ─────────────────────────────────────────────────────────────────────


def test_no_file_names_document_text_chat_or_secrets_in_the_logs(caplog):
    caplog.set_level(logging.DEBUG)  # every logger, every level
    app = create_app(make_settings(llm_enabled=True))
    with UserClient(app, password=SECRET) as client:
        session = client.cookies[SESSION_COOKIE]
        # A failed sign-in carrying a secret.
        client.post("/api/auth/login", json={"username": client.username, "password": SECRET + "x"})

        # Upload, result, original file, list.
        pdf = make_pdf(2) + OCR_TEXT.encode()
        done = client.process(files={"document": (FILENAME, pdf, "application/pdf")}).json()
        job_id = done["job_id"]
        assert client.get(f"/api/ocr/jobs/{job_id}").status_code == 200
        assert client.get(f"/api/ocr/jobs/{job_id}/file").status_code == 200
        assert client.get("/api/ocr/jobs").json()[0]["filename"] == FILENAME

        # Corrections are document text.
        assert client.put(f"/api/ocr/jobs/{job_id}/corrections", json={"corrections": {"0:0": OCR_TEXT}}).status_code == 204

        # Exports: single downloads (named after the file, containing its text) and a ZIP.
        for fmt in ("txt", "docx", "html", "json", "pdf", "xlsx"):
            client.get(f"/api/ocr/jobs/{job_id}/export", params={"format": fmt, "language": "ms"})
        started = client.post("/api/ocr/exports", json={"format": "txt", "job_ids": [job_id]})
        assert started.status_code == 202
        export_id = started.json()["export_id"]
        for _ in range(500):
            if client.get(f"/api/ocr/exports/{export_id}").json()["status"] in ("done", "failed"):
                break
            time.sleep(0.02)
        assert client.get(f"/api/ocr/exports/{export_id}/download").status_code == 200

        # Assistant with the document shared.
        chat = client.post(
            "/api/assistant/chat",
            json={"message": CHAT, "language": "en", "include_document_context": True, "document_context": OCR_TEXT},
        )
        assert chat.status_code == 200 and chat.json()["document_context_used"]

        # Failures: a damaged file, an OCR service failure, a refused file type.
        damaged = client.post("/api/ocr/process", files={"document": (FILENAME, b"%PDF-1.7 " + OCR_TEXT.encode(), "application/pdf")})
        assert damaged.status_code == 422
        failed = client.process(files={"document": (FAILING_FILENAME, make_pdf(1), "application/pdf")})
        assert failed.status_code == 502
        refused = client.post("/api/ocr/process", files={"document": (FILENAME.replace(".pdf", ".exe"), b"MZ", "application/octet-stream")})
        assert refused.status_code == 422

        # Delete.
        assert client.delete(f"/api/ocr/jobs/{job_id}").status_code == 200

    logged = everything_logged(caplog.records)
    assert caplog.records, "the flow above should have logged something"
    for sentinel in (FILENAME, "PRIVATE_FILENAME_SENTINEL", OCR_TEXT, CHAT, SECRET, session):
        assert sentinel not in logged, f"{sentinel[:20]}… reached the logs"


def test_ai_document_tools_log_no_document_text_questions_or_replies(caplog, fake_llm):
    """Every AI tool over a document whose text, question and request are sentinels: the fake model
    quotes them back (so they are in the prompts and the stored results), but never in the logs."""
    question = "PRIVATE_QUESTION_SENTINEL_77120 Invoice number?"
    request = "PRIVATE_REQUEST_SENTINEL_33911 Invoice number"
    line = f"Invoice number: {OCR_TEXT} D0cument"
    caplog.set_level(logging.DEBUG)
    app = create_app(make_settings(llm_enabled=True))
    with UserClient(app) as client:
        done = client.process(files={"document": (FILENAME, make_pdf(1), "application/pdf")}).json()
        job_id = done["job_id"]
        assert client.put(f"/api/ocr/jobs/{job_id}/corrections", json={"corrections": {"0:1": line}}).status_code == 204
        fields = {"version": 1, "category": "invoice", "custom_fields": [], "extracted_at": "2026-01-01T00:00:00Z",
                  "method": "rules", "line_items": None,
                  "items": [{"key": "invoice_number", "label": "Invoice number", "kind": "reference",
                             "multiple": False, "status": "missing", "values": []}]}
        run_sql(app, "UPDATE documents SET body = body || jsonb_build_object('fields', %s::jsonb) WHERE id = %s",
                (json.dumps(fields), job_id))
        tasks = {}
        for tool, params in (("summary", {}), ("translation", {"target": "ms"}), ("question", {"question": question}),
                             ("find", {"request": request}), ("review", {}), ("fields", {})):
            started = client.post(f"/api/ocr/jobs/{job_id}/ai", json={"tool": tool, "consent": True, "params": params})
            assert started.status_code == 202, started.text
            tasks[tool] = started.json()["id"]
        finished = {}
        for tool, task_id in tasks.items():
            for _ in range(500):
                finished[tool] = client.get(f"/api/ocr/jobs/{job_id}/ai/{task_id}").json()
                if finished[tool]["status"] in ("done", "failed"):
                    break
                time.sleep(0.02)
        # Invalid replies are retried and logged too.
        fake_llm.json_replies = [f'{{"overview": "{OCR_TEXT}"', "not json"]
        failed = client.post(f"/api/ocr/jobs/{job_id}/ai", json={"tool": "summary", "consent": True}).json()
        for _ in range(500):
            if client.get(f"/api/ocr/jobs/{job_id}/ai/{failed['id']}").json()["status"] == "failed":
                break
            time.sleep(0.02)
        assert client.delete(f"/api/ocr/jobs/{job_id}").status_code == 200

    assert {tool: task["status"] for tool, task in finished.items()} == dict.fromkeys(tasks, "done")
    assert OCR_TEXT in json.dumps(finished["find"]["result"])  # the sentinel really went through the model
    assert finished["fields"]["result"]["suggestions"][0]["verified"] is True
    assert finished["review"]["result"]["suggestions"][0]["original"] == "D0cument"
    assert any(OCR_TEXT in json.dumps(chat) for chat in fake_llm.chats)
    logged = everything_logged(caplog.records)
    for sentinel in (OCR_TEXT, "PRIVATE_QUESTION_SENTINEL", "PRIVATE_REQUEST_SENTINEL", "PRIVATE_FILENAME_SENTINEL",
                     "Invoice number", "Fake summary", "[ms]"):
        assert sentinel not in logged, f"{sentinel[:20]}… reached the logs"


def test_key_information_values_never_reach_the_logs(caplog):
    """A key_information upload (custom field names and found values), a field correction and an
    extraction carrying sentinels: none of them is logged."""
    field_name = "PRIVATE_FIELD_NAME_SENTINEL_3391"
    field_value = "PRIVATE_FIELD_VALUE_SENTINEL_7720"
    # "invoice" in the name: the fake returns its synthetic invoice (tests/fakes/ocr_service.py).
    filename = "PRIVATE_FILENAME_SENTINEL_invoice.pdf"
    caplog.set_level(logging.DEBUG)
    app = create_app(make_settings())
    with UserClient(app) as client:
        done = client.process(
            files={"document": (filename, make_pdf(1), "application/pdf")},
            data={"goal": "key_information", "field_category": "invoice", "custom_field": [field_name]},
        )
        assert done.status_code == 200, done.text
        job_id = done.json()["job_id"]
        found = {item["key"]: item for item in done.json()["fields"]["items"]}
        assert found["invoice_number"]["values"][0]["value"] == "INV-2024-001"
        correction = {"value": field_value, "normalized": None, "page": 0, "element": 2,
                      "evidence": field_value, "source": "user"}
        saved = client.put(f"/api/ocr/jobs/{job_id}/fields/corrections",
                           json={"corrections": {"custom:1": {"values": [correction]}}})
        assert saved.status_code == 200
        refused = client.put(f"/api/ocr/jobs/{job_id}/fields/corrections",
                             json={"corrections": {field_value: {"values": [correction]}}})
        assert refused.status_code == 422
        again = client.post(f"/api/ocr/jobs/{job_id}/fields/extract",
                            json={"category": "invoice", "custom_fields": [field_name]})
        assert again.status_code == 200
        for fmt in ("json", "xlsx", "csv"):
            client.get(f"/api/ocr/jobs/{job_id}/export", params={"format": fmt})
        assert client.delete(f"/api/ocr/jobs/{job_id}").status_code == 200

    logged = everything_logged(caplog.records)
    assert caplog.records
    for sentinel in (field_name, field_value, "PRIVATE_FILENAME_SENTINEL", "INV-2024-001", "RM 1,350.00"):
        assert sentinel not in logged, f"{sentinel[:20]}… reached the logs"


def test_startup_does_not_log_file_system_paths(caplog, tmp_path):
    caplog.set_level(logging.DEBUG)
    create_app(make_settings(data_dir=tmp_path / "private-data-dir"))
    assert "private-data-dir" not in everything_logged(caplog.records)


# ── Assistant: document text only after an explicit opt-in ───────────────────


def test_without_opt_in_the_model_receives_no_document_text():
    fake = ScriptedOllama()
    with live_app(fake) as client:
        # The flag is absent (defaults to false) even though the browser sent text along.
        assert client.post("/api/assistant/chat", json={"message": "Hi", "document_context": OCR_TEXT}).status_code == 200
        assert client.post(
            "/api/assistant/chat", json={"message": "Hi", "include_document_context": False, "document_context": OCR_TEXT}
        ).status_code == 200
    assert len(fake.chat_payloads) == 2
    for payload in fake.chat_payloads:
        assert OCR_TEXT not in str(payload)


def test_with_opt_in_only_the_chosen_text_is_sent():
    fake = ScriptedOllama()
    with live_app(fake) as client:
        response = client.post(
            "/api/assistant/chat", json={"message": "Hi", "include_document_context": True, "document_context": OCR_TEXT}
        )
    assert response.status_code == 200 and response.json()["document_context_used"]
    assert OCR_TEXT in str(fake.chat_payloads[0])


@pytest.mark.parametrize(
    ("base_url", "location"),
    [
        ("http://localhost:11434", "platform_server"),
        ("http://127.0.0.1:11434", "platform_server"),
        ("http://[::1]:11434", "platform_server"),
        ("http://10.0.0.5:11434", "other_server"),
        ("https://llm.example.org", "other_server"),
    ],
)
def test_status_says_where_shared_text_goes_without_the_url(base_url, location):
    with live_app(ScriptedOllama(), llm_base_url=base_url) as client:
        status = client.get("/api/assistant/status").json()
    assert status["model_location"] == location
    assert urlsplit(base_url).hostname not in str(status)

# ── Private answers are never cached ─────────────────────────────────────────


def test_private_answers_are_marked_no_store(client):
    body = client.process(
        files={"document": ("scan-pictures.png", SAMPLE_BYTES["png"], "image/png")},
        data={"goal": "accessible"},
    )
    assert body.status_code == 200, body.text
    result = body.json()
    job_id = result["job_id"]
    assert body.headers["cache-control"] == "no-store"
    image = next(e["image_url"] for p in result["result"]["pages"] for e in p["elements"] if e["image_url"])
    service_job, filename = parse_image_url(image)
    for path in (
        "/api/ocr/jobs",
        f"/api/ocr/jobs/{job_id}",
        "/api/account/usage",
        "/api/auth/me",
        "/api/assistant/status",
        f"/api/ocr/media/{service_job}/{filename}",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "no-store" in response.headers["cache-control"], path
    assert client.get(f"/api/ocr/jobs/{job_id}/file").headers["cache-control"] == "private, no-store"
    # Errors too (they can name what was refused).
    assert client.get("/api/ocr/jobs/not-a-job").headers["cache-control"] == "no-store"


# ── Facts shown in the privacy notice ─────────────────────────────────────────


def test_options_report_the_configured_retention_period():
    with UserClient(create_app(make_settings(retention_hours=6))) as client:
        assert client.get("/api/ocr/options").json()["retention_hours"] == 6
