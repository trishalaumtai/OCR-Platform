"""Background jobs for long documents: mock lifecycle, live polling against a fake service, routes."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.platform import MockScenario
from app.services.document_processing import JobRecord, JobRegistry
from app.services.live_ocr import LiveOcrClient
from app.services.mock_ocr import SCENARIOS, MockOcrClient, load_fixture_json

from .conftest import SAMPLE_BYTES, make_settings


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def post(client, **form):
    return client.post(
        "/api/ocr/process", files={"document": ("long.pdf", SAMPLE_BYTES["pdf"], "application/pdf")}, data=form
    )


@pytest.fixture
def mock_jobs():
    clock = Clock()
    settings = make_settings(ocr_mock_job_seconds=4)
    with TestClient(create_app(settings, ocr_client=MockOcrClient(settings, clock=clock))) as client:
        yield client, clock


# ── Mock mode ───────────────────────────────────────────────────────────────


def test_long_document_goes_queued_running_done(mock_jobs):
    client, clock = mock_jobs
    started = post(client, mock_scenario="long_document", goal="text_only")
    assert started.status_code == 202
    job = started.json()
    assert job["status"] == "queued" and job["simulated"] is True and job["source"] == "mock"
    assert job["poll_url"] == f"/api/ocr/jobs/{job['job_id']}"

    assert client.get(job["poll_url"]).json()["status"] == "queued"
    clock.now += 2
    running = client.get(job["poll_url"])
    assert running.status_code == 202 and running.json()["status"] == "running"
    clock.now += 3
    done = client.get(job["poll_url"])
    assert done.status_code == 200
    body = done.json()
    assert body["status"] == "completed" and body["simulated"] is True
    assert body["result"]["page_count"] == 12 and len(body["result"]["pages"]) == 12
    # The final response keeps what was asked for when the job started.
    assert body["goal"] == "text_only"
    assert body["uploaded_file"]["filename"] == "long.pdf"
    assert body["mock_scenario"] == "long_document"
    assert "NOT recognised" in body["notice"]


def test_picture_options_apply_to_the_finished_job(mock_jobs):
    client, clock = mock_jobs
    job = post(client, mock_scenario="long_document", goal="text_only").json()
    clock.now += 10
    assert client.get(job["poll_url"]).json()["options"]["describe_pictures"] is False


def test_unknown_or_malformed_job_ids(mock_jobs):
    client, _ = mock_jobs
    missing = client.get("/api/ocr/jobs/never-started")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "job_not_found"
    assert client.get("/api/ocr/jobs/bad%20id%2F..").status_code in (404, 422)


def test_long_document_fixture_is_contract_valid():
    data = load_fixture_json(SCENARIOS[MockScenario.long_document].fixture)
    assert data["page_count"] == 12 and len(data["pages"]) == 12


def test_registry_is_bounded_and_expires():
    clock = Clock()
    registry = JobRegistry(max_jobs=2, ttl_seconds=60, clock=clock)
    record = JobRecord(goal="text_only", options=None, expert_overrides_used=False, uploaded_file=None,  # type: ignore[arg-type]
                       mock_scenario=None, created=clock.now)
    for job_id in ("a", "b", "c"):
        registry.add(job_id, record)
    assert registry.get("a") is None and registry.get("c") is not None
    clock.now += 61
    assert registry.get("c") is None


# ── Live mode against a fake OCR service ────────────────────────────────────


GOOD_RESULT = load_fixture_json(SCENARIOS[MockScenario.standard].fixture)


class FakeService:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            return httpx.Response(202, json={"job_id": "svc-job-1", "status": "queued", "result_url": "/ocr/jobs/svc-job-1"})
        status = self.statuses.pop(0)
        if isinstance(status, httpx.Response):
            return status
        body = {"job_id": "svc-job-1", "kind": "single", "status": status, "created_at": "t", "updated_at": "t"}
        if status == "done":
            body["result"] = GOOD_RESULT
        if status == "error":
            body["error"] = "nemotron-parse failed on page 11"
        return httpx.Response(200, content=json.dumps(body).encode(), headers={"content-type": "application/json"})


def live(fake: FakeService) -> TestClient:
    settings = make_settings(ocr_mock_mode=False, ocr_service_url="http://ocr.test:8088", ocr_service_api_key="k")
    return TestClient(create_app(settings, ocr_client=LiveOcrClient(settings, transport=httpx.MockTransport(fake.handler))))


def test_live_202_is_followed_until_done():
    fake = FakeService(["running", "done"])
    with live(fake) as client:
        started = post(client)
        assert started.status_code == 202
        job = started.json()
        assert job["job_id"] == "svc-job-1" and job["simulated"] is False
        assert client.get(job["poll_url"]).json()["status"] == "running"
        done = client.get(job["poll_url"])
    assert done.status_code == 200
    assert done.json()["result"]["document_name"] == GOOD_RESULT["document_name"]
    assert done.json()["notice"] is None
    polls = [r for r in fake.requests if r.method == "GET"]
    assert [str(r.url) for r in polls] == ["http://ocr.test:8088/ocr/jobs/svc-job-1"] * 2
    assert all(r.headers["authorization"] == "Bearer k" for r in polls)


def test_live_job_error_is_a_502_not_a_result():
    with live(FakeService(["error"])) as client:
        job = post(client).json()
        failed = client.get(job["poll_url"])
    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "ocr_job_failed"
    assert "page 11" in failed.json()["error"]["message"]


@pytest.mark.parametrize(
    "answer, status, code",
    [
        (httpx.Response(404, json={"detail": "unknown job_id"}), 404, "job_not_found"),
        (httpx.Response(401, json={"detail": "bad token"}), 502, "ocr_service_auth_failed"),
        (httpx.Response(200, json={"not": "a job"}), 502, "invalid_ocr_response"),
        (httpx.Response(500, text="boom"), 502, "ocr_service_failed"),
    ],
)
def test_live_poll_errors(answer, status, code):
    with live(FakeService([answer])) as client:
        job = post(client).json()
        response = client.get(job["poll_url"])
    assert response.status_code == status and response.json()["error"]["code"] == code


def test_jobs_not_started_here_are_never_forwarded():
    fake = FakeService([])
    with live(fake) as client:
        response = client.get("/api/ocr/jobs/someone-elses-job")
    assert response.status_code == 404
    assert fake.requests == []
