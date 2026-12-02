"""LiveOcrClient against a fake OCR service (httpx.MockTransport). No real network is used."""

import asyncio
import json

import httpx
import pytest

from app.errors import PlatformError
from app.schemas.platform import MockScenario, ServiceOptions
from app.services.file_service import ValidatedDocument
from app.services.live_ocr import LiveOcrClient
from app.services.mock_ocr import SCENARIOS, load_fixture_json

from .conftest import SAMPLE_BYTES, make_settings

DOCUMENT = ValidatedDocument(
    filename="scan.pdf", extension="pdf", detected_format="pdf", content_type="application/pdf", data=SAMPLE_BYTES["pdf"]
)
GOOD_RESULT = load_fixture_json(SCENARIOS[MockScenario.standard].fixture)


DEFAULT_OPTIONS = ServiceOptions(describe_pictures=False, include_crops=True)


def run(handler, options=DEFAULT_OPTIONS, **settings_overrides):
    settings = make_settings(ocr_mock_mode=False, ocr_service_url="http://ocr.test:8088", **settings_overrides)
    client = LiveOcrClient(settings, transport=httpx.MockTransport(handler))
    return asyncio.run(client.process(DOCUMENT, options))


def test_sends_contract_request_and_returns_live_result():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        return httpx.Response(200, json=GOOD_RESULT)

    response = run(handler, ocr_service_api_key="k1")
    request = seen["request"]
    assert request.method == "POST" and request.url.path == "/ocr"
    # mode/engine are not sent, so the OCR service applies its own configured defaults.
    assert dict(request.url.params) == {"describe_pictures": "false", "include_crops": "true", "async": "false"}
    assert request.headers["authorization"] == "Bearer k1"
    assert b'name="document"; filename="scan.pdf"' in request.content
    assert response.source == "live" and response.simulated is False and response.notice is None
    assert response.result.document_name == GOOD_RESULT["document_name"]


def test_expert_mode_and_engine_are_forwarded():
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json=GOOD_RESULT)

    run(handler, ServiceOptions(mode="text_layer", engine="nemotron-parse", describe_pictures=True, include_crops=False))
    assert seen["params"]["mode"] == "text_layer" and seen["params"]["engine"] == "nemotron-parse"


def test_no_auth_header_without_key():
    def handler(request):
        assert "authorization" not in request.headers
        return httpx.Response(200, json=GOOD_RESULT)

    run(handler)


@pytest.mark.parametrize(
    "status, body, expected_status, expected_code",
    [
        (401, {"detail": "invalid or missing bearer token"}, 502, "ocr_service_auth_failed"),
        (413, {"detail": "file larger than 100 MB"}, 413, "file_too_large"),
        (422, {"detail": "empty file"}, 422, "ocr_service_rejected_document"),
        (502, {"detail": "nemotron-parse failed"}, 502, "ocr_service_failed"),
        (504, {"detail": "timed out after 1800s"}, 504, "ocr_service_timeout"),
        (500, "Internal Server Error", 502, "ocr_service_failed"),
        (202, {"job_id": "j1", "status": "queued", "result_url": "/ocr/jobs/j1"}, 501, "async_job_not_supported"),
        (202, {"no": "job id"}, 502, "invalid_ocr_response"),
        (200, {"unexpected": "shape"}, 502, "invalid_ocr_response"),
    ],
)
def test_error_mapping(status, body, expected_status, expected_code):
    def handler(request):
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, content=json.dumps(body).encode(), headers={"content-type": "application/json"})

    with pytest.raises(PlatformError) as info:
        run(handler)
    assert (info.value.status_code, info.value.code) == (expected_status, expected_code)
    assert info.value.simulated is False


def test_connection_error_is_503_and_does_not_fall_back_to_mock():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(PlatformError) as info:
        run(handler)
    assert info.value.code == "ocr_service_unreachable" and info.value.status_code == 503


def test_timeout_is_504():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(PlatformError) as info:
        run(handler)
    assert info.value.code == "ocr_service_timeout"


def test_invalid_service_url_is_rejected_at_startup():
    with pytest.raises(ValueError):
        make_settings(ocr_service_url="ftp://nope")
