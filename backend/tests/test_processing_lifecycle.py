"""Day 3: the processing lifecycle end to end through the API.

Successful and failed requests (against the fake OCR service), option validation before the
OCR client is called, an unreachable service, a missing OCR_SERVICE_URL failing clearly, and the
async-job types matching the OCR service's contract.
"""

from __future__ import annotations

import logging

import httpx
import pytest

from app.main import create_app
from app.schemas.ocr_service import JobAccepted, SingleJobStatus
from app.schemas.platform import ProcessDocumentResponse
from app.services.live_ocr import LiveOcrClient

from .conftest import UserClient, SAMPLE_BYTES, make_settings, follow
from .fakes.ocr_service import load_fixture_json


def post(client, filename="a.pdf", data=SAMPLE_BYTES["pdf"], **form):
    return follow(client, client.post("/api/ocr/process", files={"document": (filename, data, "application/pdf")}, data=form))


class RecordingClient:
    """Stands in for the OCR client and counts how often it is called."""

    def __init__(self):
        self.calls = 0

    async def process(self, document, options):
        self.calls += 1
        raise AssertionError("the OCR client must not be called for an invalid request")


# -- Successful and failed requests -------------------------------------------


def test_successful_request(client):
    response = post(client, filename="invoice-table.pdf", goal="tables")
    assert response.status_code == 200
    body = response.json()
    # Validates the whole envelope, including the nested OCR result contract.
    parsed = ProcessDocumentResponse.model_validate(body)
    assert parsed.status == "completed"
    assert parsed.goal.value == "tables"
    assert any(e.type == "Table" for p in parsed.result.pages for e in p.elements)
    assert parsed.result.document_name == "invoice-table.pdf"


def test_failed_request(client):
    response = post(client, filename="x-failure.pdf")
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "ocr_service_failed"
    assert set(error) == {"code", "message"}
    # A failure never carries a partial result.
    assert "result" not in response.json()


def test_server_recovers_after_a_failure(client):
    assert post(client, filename="x-failure.pdf").status_code == 502
    assert post(client, filename="a.pdf").status_code == 200


# -- Options are validated before the OCR client is called -------------------


@pytest.mark.parametrize(
    "settings, form, expected_code",
    [
        ({}, {"goal": "everything"}, "invalid_request"),
        ({}, {"mode": "fastest"}, "invalid_request"),
        ({}, {"engine": "tesseract"}, "invalid_request"),
        ({}, {"describe_pictures": "sometimes"}, "invalid_request"),
        ({"expert_mode": False}, {"mode": "auto"}, "expert_options_disabled"),
    ],
    ids=["goal", "mode", "engine", "bool", "expert-off"],
)
def test_invalid_options_never_reach_the_ocr_client(settings, form, expected_code):
    recorder = RecordingClient()
    with UserClient(create_app(make_settings(**settings), ocr_client=recorder)) as client:
        response = post(client, **form)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == expected_code
    assert recorder.calls == 0


def test_options_are_checked_before_the_file():
    # An empty file AND disabled expert options: the cheap option check answers first.
    with UserClient(create_app(make_settings(expert_mode=False))) as client:
        response = post(client, data=b"", mode="auto")
    assert response.json()["error"]["code"] == "expert_options_disabled"


def test_options_report_the_processing_timeout():
    with UserClient(create_app(make_settings(ocr_request_timeout=45))) as client:
        assert client.get("/api/ocr/options").json()["processing_timeout_seconds"] == 45


def test_the_app_always_uses_the_live_client():
    from app.services.ocr_client import build_ocr_client

    assert isinstance(build_ocr_client(make_settings()), LiveOcrClient)
    assert isinstance(build_ocr_client(make_settings(ocr_service_url="")), LiveOcrClient)


def test_old_mock_settings_in_env_file_are_ignored(tmp_path):
    """A backend/.env from an older version may still say OCR_MOCK_MODE=...: startup must not fail."""
    from app.config import Settings

    env = tmp_path / ".env"
    env.write_text("OCR_MOCK_MODE=true\nLLM_MOCK_MODE=true\nOCR_MOCK_DELAY_SECONDS=0.8\nOCR_SERVICE_URL=http://ocr.test:8088\n")
    settings = Settings(_env_file=env)
    assert settings.ocr_service_url == "http://ocr.test:8088"
    assert not hasattr(settings, "ocr_mock_mode") and not hasattr(settings, "llm_mock_mode")


def test_unreachable_service_is_a_clear_503():
    """No fallback of any kind: a service that cannot be reached is reported as such."""
    settings = make_settings(ocr_service_url="http://ocr.test:8088")

    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    app = create_app(settings, ocr_client=LiveOcrClient(settings, transport=httpx.MockTransport(refuse)))
    with UserClient(app) as client:
        response = post(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ocr_service_unreachable"


# -- No OCR_SERVICE_URL: fails clearly -----------------------------------------


def test_missing_url_warns_at_startup_and_fails_each_request(caplog, fake_ocr):
    with caplog.at_level(logging.WARNING, logger="app.main"):
        app = create_app(make_settings(ocr_service_url=""))
    assert any("OCR_SERVICE_URL is not set" in r.getMessage() for r in caplog.records)

    with UserClient(app) as client:
        assert client.get("/api/health").json()["ocr_service"] == "not_configured"
        response = post(client)
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "live_service_not_configured" and set(error) == {"code", "message"}
    assert "OCR_SERVICE_URL" in error["message"]
    assert fake_ocr.received == []  # nothing was sent anywhere


# -- Future async jobs: types match the OCR service ---------------------------


def test_job_types_accept_the_service_shapes():
    accepted = JobAccepted.model_validate({"job_id": "j1", "status": "queued", "result_url": "/ocr/jobs/j1"})
    assert accepted.status == "queued"
    done = SingleJobStatus.model_validate(
        {
            "job_id": "j1",
            "kind": "single",
            "status": "done",
            "created_at": "2026-12-02T09:00:00+00:00",
            "updated_at": "2026-12-02T09:01:00+00:00",
            "result": load_fixture_json("multi_page"),
        }
    )
    assert done.result is not None and done.result.page_count == 3
