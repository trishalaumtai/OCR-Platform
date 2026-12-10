"""Day 3: the processing lifecycle end to end through the API.

Successful and failed mock requests, option validation before the OCR client is called,
mock mode never touching the network, live mode failing clearly without a URL, and the
future async-job types matching the OCR service's contract.
"""

from __future__ import annotations

import logging
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.ocr_service import JobAccepted, SingleJobStatus
from app.schemas.platform import MockScenario, ProcessDocumentResponse
from app.services.mock_ocr import MOCK_NOTICE, MockOcrClient, SCENARIOS, load_fixture_json

from .conftest import UserClient, SAMPLE_BYTES, make_settings


def post(client, filename="a.pdf", data=SAMPLE_BYTES["pdf"], **form):
    return client.post("/api/ocr/process", files={"document": (filename, data, "application/pdf")}, data=form)


class RecordingClient:
    """Stands in for the OCR client and counts how often it is called."""

    source = "mock"

    def __init__(self):
        self.calls = 0

    async def process(self, document, options, mock_scenario=None):
        self.calls += 1
        raise AssertionError("the OCR client must not be called for an invalid request")


# -- Successful and failed mock requests -------------------------------------


def test_successful_mock_request(client):
    response = post(client, goal="tables", mock_scenario="table")
    assert response.status_code == 200
    body = response.json()
    # Validates the whole envelope, including the nested OCR result contract.
    parsed = ProcessDocumentResponse.model_validate(body)
    assert parsed.status == "completed"
    assert (parsed.source, parsed.simulated, parsed.notice) == ("mock", True, MOCK_NOTICE)
    assert parsed.goal.value == "tables" and parsed.mock_scenario is MockScenario.table
    # The fixture keeps its own name: it never pretends to be the uploaded file.
    assert parsed.result.document_name != "a.pdf"


def test_failed_mock_request(client):
    response = post(client, mock_scenario="failure")
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["simulated"] is True and error["code"] == "ocr_service_failed"
    assert set(error) == {"code", "message", "simulated"}
    # A failure never carries a partial result.
    assert "result" not in response.json()


def test_server_recovers_after_a_failure(client):
    assert post(client, mock_scenario="failure").status_code == 502
    assert post(client, mock_scenario="standard").status_code == 200


# -- Options are validated before the OCR client is called -------------------


@pytest.mark.parametrize(
    "settings, form, expected_code",
    [
        ({}, {"goal": "everything"}, "invalid_request"),
        ({}, {"mode": "fastest"}, "invalid_request"),
        ({}, {"engine": "tesseract"}, "invalid_request"),
        ({}, {"describe_pictures": "sometimes"}, "invalid_request"),
        ({}, {"mock_scenario": "haunted"}, "invalid_request"),
        ({"expert_mode": False}, {"mode": "auto"}, "expert_options_disabled"),
        ({"app_env": "production"}, {"mock_scenario": "table"}, "mock_scenario_unavailable"),
    ],
    ids=["goal", "mode", "engine", "bool", "scenario", "expert-off", "scenario-off"],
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


# -- Mock mode never touches the network --------------------------------------


@pytest.fixture
def network_attempts(monkeypatch) -> list[str]:
    """Records (and blocks) every outgoing HTTP request or socket connection."""
    attempts: list[str] = []

    async def record_send(self, request, *args, **kwargs):
        attempts.append(f"httpx {request.url}")
        raise httpx.ConnectError("blocked by test", request=request)

    def record_connect(*args, **kwargs):
        attempts.append(f"socket {args[1:] or kwargs}")
        raise OSError("blocked by test")

    monkeypatch.setattr(httpx.AsyncClient, "send", record_send)
    monkeypatch.setattr(socket, "create_connection", record_connect)
    monkeypatch.setattr(socket.socket, "connect", record_connect)
    return attempts


def test_mock_mode_makes_zero_external_requests(network_attempts):
    """Even with a service URL and key configured, mock mode must not open any connection."""
    settings = make_settings(ocr_service_url="http://ocr.test:8088", ocr_service_api_key="secret-key")
    app = create_app(settings)
    assert isinstance(app.state.ocr_client, MockOcrClient)
    with UserClient(app) as client:
        for scenario in MockScenario:
            response = post(client, mock_scenario=scenario.value)
            expected = {MockScenario.failure: 502, MockScenario.long_document: 202}.get(scenario, 200)
            assert response.status_code == expected
    assert network_attempts == []


def test_the_network_detector_does_catch_live_requests(network_attempts):
    """Control for the test above: the same detector sees live mode's request."""
    settings = make_settings(ocr_mock_mode=False, ocr_service_url="http://ocr.test:8088")
    with UserClient(create_app(settings)) as client:
        response = post(client)
    assert network_attempts == ["httpx http://ocr.test:8088/ocr?describe_pictures=false&include_crops=true&async=false"]
    # Unreachable service: a clear 503, never a fallback to mock data.
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ocr_service_unreachable"


# -- Live mode without a URL fails clearly ------------------------------------


def test_live_mode_without_url_warns_at_startup_and_fails_each_request(caplog):
    with caplog.at_level(logging.WARNING, logger="app.main"):
        app = create_app(make_settings(ocr_mock_mode=False))
    assert any("OCR_SERVICE_URL is not set" in r.getMessage() for r in caplog.records)

    with UserClient(app) as client:
        assert client.get("/api/health").json()["ocr_mode"] == "live"
        response = post(client)
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "live_service_not_configured" and error["simulated"] is False
    assert "OCR_SERVICE_URL" in error["message"]


def test_live_mode_never_falls_back_to_a_mock_result():
    with UserClient(create_app(make_settings(ocr_mock_mode=False))) as client:
        body = post(client, mock_scenario="standard").json()
    # Scenarios are mock-only: rejected, not quietly served from fixtures.
    assert body["error"]["code"] == "mock_scenario_unavailable"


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
            "result": load_fixture_json(SCENARIOS[MockScenario.multi_page].fixture),
        }
    )
    assert done.result is not None and done.result.page_count == 3
