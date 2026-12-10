"""Baseline privacy (docs/PRIVACY_AND_SECURITY.md): nothing personal in the logs, the assistant only
gets document text after an explicit opt-in, private answers are never cached, and the facts the
privacy notice shows come from the configuration. Synthetic sentinels only; no real OCR or model."""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

import pytest

from app.main import create_app
from app.services.identity import SESSION_COOKIE
from app.services.media import parse_image_url

from .conftest import UserClient, make_pdf, make_settings
from .test_assistant import FakeOllama, live_app

FILENAME = "PRIVATE_FILENAME_SENTINEL_92841.pdf"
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
    app = create_app(make_settings(llm_enabled=True, llm_mock_mode=True))
    with UserClient(app, password=SECRET) as client:
        session = client.cookies[SESSION_COOKIE]
        # A failed sign-in carrying a secret.
        client.post("/api/auth/login", json={"username": client.username, "password": SECRET + "x"})

        # Upload, result, original file, list.
        pdf = make_pdf(2) + OCR_TEXT.encode()
        done = client.post("/api/ocr/process", files={"document": (FILENAME, pdf, "application/pdf")}).json()
        job_id = done["job_id"]
        assert client.get(f"/api/ocr/jobs/{job_id}").status_code == 200
        assert client.get(f"/api/ocr/jobs/{job_id}/file").status_code == 200
        assert client.get("/api/ocr/jobs").json()[0]["filename"] == FILENAME

        # Corrections are document text.
        assert client.put(f"/api/ocr/jobs/{job_id}/corrections", json={"corrections": {"0:0": OCR_TEXT}}).status_code == 204

        # Assistant with the document shared.
        chat = client.post(
            "/api/assistant/chat",
            json={"message": CHAT, "language": "en", "include_document_context": True, "document_context": OCR_TEXT},
        )
        assert chat.status_code == 200 and chat.json()["document_context_used"]

        # Failures: a damaged file, a simulated OCR failure, a refused file type.
        damaged = client.post("/api/ocr/process", files={"document": (FILENAME, b"%PDF-1.7 " + OCR_TEXT.encode(), "application/pdf")})
        assert damaged.status_code == 422
        failed = client.post(
            "/api/ocr/process", files={"document": (FILENAME, make_pdf(1), "application/pdf")}, data={"mock_scenario": "failure"}
        )
        assert failed.status_code == 502
        refused = client.post("/api/ocr/process", files={"document": (FILENAME.replace(".pdf", ".exe"), b"MZ", "application/octet-stream")})
        assert refused.status_code == 422

        # Delete.
        assert client.delete(f"/api/ocr/jobs/{job_id}").status_code == 200

    logged = everything_logged(caplog.records)
    assert caplog.records, "the flow above should have logged something"
    for sentinel in (FILENAME, "PRIVATE_FILENAME_SENTINEL", OCR_TEXT, CHAT, SECRET, session):
        assert sentinel not in logged, f"{sentinel[:20]}… reached the logs"


def test_startup_does_not_log_file_system_paths(caplog, tmp_path):
    caplog.set_level(logging.DEBUG)
    create_app(make_settings(data_dir=tmp_path / "private-data-dir"))
    assert "private-data-dir" not in everything_logged(caplog.records)


# ── Assistant: document text only after an explicit opt-in ───────────────────


def test_without_opt_in_the_model_receives_no_document_text():
    fake = FakeOllama()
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
    fake = FakeOllama()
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
    with live_app(FakeOllama(), llm_base_url=base_url) as client:
        status = client.get("/api/assistant/status").json()
    assert status["model_location"] == location
    assert urlsplit(base_url).hostname not in str(status)


def test_mock_assistant_sends_nothing_anywhere():
    with UserClient(create_app(make_settings(llm_enabled=True, llm_mock_mode=True))) as client:
        assert client.get("/api/assistant/status").json()["model_location"] == "mock"


# ── Private answers are never cached ─────────────────────────────────────────


def test_private_answers_are_marked_no_store(client):
    body = client.post(
        "/api/ocr/process",
        files={"document": ("a.png", b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 30, "image/png")},
        data={"mock_scenario": "pictures", "goal": "accessible"},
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
