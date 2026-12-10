"""Picture crop proxy: mock placeholder, access rules, live forwarding with the key."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.live_ocr import LiveOcrClient
from app.services.media import parse_image_url, placeholder_png

from .conftest import UserClient, SAMPLE_BYTES, make_settings

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def process(client, **form):
    return client.post(
        "/api/ocr/process", files={"document": ("a.png", SAMPLE_BYTES["png"], "image/png")}, data=form
    )


def test_mock_pictures_are_served_as_a_placeholder(client):
    body = process(client, mock_scenario="pictures", goal="accessible").json()
    urls = [e["image_url"] for p in body["result"]["pages"] for e in p["elements"] if e["image_url"]]
    assert urls, "the accessible goal keeps picture crops"
    job_id, filename = parse_image_url(urls[0])
    response = client.get(f"/api/ocr/media/{job_id}/{filename}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-simulated"] == "true"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content == placeholder_png() and response.content.startswith(b"\x89PNG")


def test_only_results_returned_by_this_platform(client):
    # Before any processing, even the fixture's own job id is unknown.
    assert client.get("/api/ocr/media/mock-pictures-0001/picture_0.png").status_code == 404
    process(client, mock_scenario="pictures", goal="accessible")
    assert client.get("/api/ocr/media/mock-pictures-0001/picture_0.png").status_code == 200
    assert client.get("/api/ocr/media/someone-else/picture_0.png").json()["error"]["code"] == "media_not_found"


@pytest.mark.parametrize(
    "path",
    [
        "/api/ocr/media/mock-pictures-0001/secret.txt",
        "/api/ocr/media/mock-pictures-0001/picture_0.png.exe",
        "/api/ocr/media/mock-pictures-0001/..%2F..%2Fetc%2Fpasswd",
        "/api/ocr/media/..%2Fjobs/picture_0.png",
    ],
)
def test_only_picture_names_are_accepted(client, path):
    process(client, mock_scenario="pictures", goal="accessible")
    assert client.get(path).status_code in (404, 422)


@pytest.mark.parametrize(
    "url, expected",
    [
        ("/media/abc-123/picture_0.png", ("abc-123", "picture_0.png")),
        ("/media/abc/picture_12.png", ("abc", "picture_12.png")),
        ("https://evil.example/media/a/picture_0.png", None),
        ("/media/a/../b/picture_0.png", None),
        (None, None),
    ],
)
def test_parse_image_url(url, expected):
    assert parse_image_url(url) == expected


# ── Live ────────────────────────────────────────────────────────────────────


def live_app(handler):
    settings = make_settings(ocr_mock_mode=False, ocr_service_url="http://ocr.test:8088", ocr_service_api_key="k")
    return UserClient(create_app(settings, ocr_client=LiveOcrClient(settings, transport=httpx.MockTransport(handler))))


def live_handler(media_response):
    from app.services.mock_ocr import SCENARIOS, load_fixture_json
    from app.schemas.platform import MockScenario

    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=load_fixture_json(SCENARIOS[MockScenario.pictures].fixture))
        return media_response

    return handler, seen


def test_live_media_is_fetched_with_the_key():
    handler, seen = live_handler(httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    with live_app(handler) as client:
        process(client)
        response = client.get("/api/ocr/media/mock-pictures-0001/picture_1.png")
    assert response.status_code == 200 and response.content == PNG
    assert response.headers["x-simulated"] == "false"
    media_request = seen[-1]
    assert str(media_request.url) == "http://ocr.test:8088/media/mock-pictures-0001/picture_1.png"
    assert media_request.headers["authorization"] == "Bearer k"


@pytest.mark.parametrize(
    "answer, status, code",
    [
        (httpx.Response(404, json={"detail": "not found"}), 404, "media_not_found"),
        (httpx.Response(200, content=b"<html>not an image</html>"), 502, "invalid_ocr_response"),
        (httpx.Response(401, json={"detail": "bad token"}), 502, "ocr_service_auth_failed"),
    ],
)
def test_live_media_errors(answer, status, code):
    handler, _ = live_handler(answer)
    with live_app(handler) as client:
        process(client)
        response = client.get("/api/ocr/media/mock-pictures-0001/picture_0.png")
    assert response.status_code == status and response.json()["error"]["code"] == code
