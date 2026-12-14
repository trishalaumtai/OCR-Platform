"""Picture crop proxy: crops from the (fake) OCR service, access rules, forwarding with the key."""

from __future__ import annotations

import httpx
import pytest

from app.main import create_app
from app.services.live_ocr import LiveOcrClient
from app.services.media import parse_image_url

from .conftest import UserClient, SAMPLE_BYTES, fake_ocr_client, make_settings, follow
from .fakes.ocr_service import FakeOcrService, load_fixture_json, picture_png

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def process(client, filename="scan-pictures.png", **form):
    return follow(client, client.post(
        "/api/ocr/process", files={"document": (filename, SAMPLE_BYTES["png"], "image/png")}, data=form
    ))


def picture_urls(body) -> list[str]:
    return [e["image_url"] for p in body["result"]["pages"] for e in p["elements"] if e["image_url"]]


def test_pictures_are_copied_when_the_job_finishes_and_served_from_the_copy(client, fake_ocr):
    body = process(client, goal="accessible").json()
    urls = picture_urls(body)
    assert urls, "the accessible goal keeps picture crops"
    # Every picture was copied from the service once, when the job finished.
    assert sorted(fake_ocr.media_requests) == sorted(set(urls))
    job_id, filename = parse_image_url(urls[0])
    response = client.get(f"/api/ocr/media/{job_id}/{filename}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert "x-simulated" not in response.headers
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content == picture_png()
    assert sorted(fake_ocr.media_requests) == sorted(set(urls))  # shown from the copy


def test_pictures_still_load_after_the_service_forgot_the_job(client, fake_ocr):
    """The OCR service drops a job after OCR_JOB_TTL_SECONDS (or a restart); the document stays."""
    body = process(client, goal="accessible").json()
    fake_ocr.results.clear()
    for url in picture_urls(body):
        job_id, filename = parse_image_url(url)
        response = client.get(f"/api/ocr/media/{job_id}/{filename}")
        assert response.status_code == 200 and response.content == picture_png()
    pictures_zip = client.get(f"/api/ocr/jobs/{body['job_id']}/export", params={"format": "images"})
    assert pictures_zip.status_code == 200 and pictures_zip.content[:2] == b"PK"


def test_a_picture_not_copied_is_fetched_once_then_kept(client, fake_ocr, monkeypatch):
    from app.services import document_processing

    async def copy_nothing(*args, **kwargs):
        return 0

    monkeypatch.setattr(document_processing, "copy_pictures", copy_nothing)
    body = process(client, goal="accessible").json()
    job_id, filename = parse_image_url(picture_urls(body)[0])
    assert client.get(f"/api/ocr/media/{job_id}/{filename}").status_code == 200
    fake_ocr.results.clear()
    assert client.get(f"/api/ocr/media/{job_id}/{filename}").content == picture_png()
    assert fake_ocr.media_requests == [f"/media/{job_id}/{filename}"]


def test_deleting_the_document_deletes_its_pictures(client, fake_ocr):
    body = process(client, goal="accessible").json()
    job_id, filename = parse_image_url(picture_urls(body)[0])
    assert client.delete(f"/api/ocr/jobs/{body['job_id']}").status_code in (200, 204)
    fake_ocr.results.clear()
    assert client.get(f"/api/ocr/media/{job_id}/{filename}").status_code == 404
    rows = client.app.state.store.database.execute(
        "SELECT count(*) AS n FROM document_media WHERE document_id = %s", (body["job_id"],)
    )
    assert rows[0]["n"] == 0


def test_only_results_returned_by_this_platform(client, fake_ocr):
    body = process(client, goal="accessible").json()
    job_id = body["result"]["job_id"]
    assert client.get(f"/api/ocr/media/{job_id}/picture_0.png").status_code == 200
    # Another user cannot read this user's crops (and the request never reaches the service).
    other = process(client, goal="accessible").json()["result"]["job_id"]
    with UserClient(client.app) as stranger:
        assert stranger.get(f"/api/ocr/media/{other}/picture_0.png").status_code == 404
    assert client.get("/api/ocr/media/someone-else/picture_0.png").json()["error"]["code"] == "media_not_found"
    # Only the two results' own pictures were copied; refused requests never reach the service.
    assert all(r.startswith((f"/media/{job_id}/", f"/media/{other}/")) for r in fake_ocr.media_requests)


def test_a_missing_crop_is_404(client):
    job_id = process(client, goal="accessible").json()["result"]["job_id"]
    response = client.get(f"/api/ocr/media/{job_id}/picture_9.png")
    assert response.status_code == 404 and response.json()["error"]["code"] == "media_not_found"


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
    process(client, goal="accessible")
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


# ── The API key, and service errors ─────────────────────────────────────────


def test_media_is_fetched_with_the_key():
    service = FakeOcrService(api_key="k")
    settings = make_settings(ocr_service_api_key="k")
    with UserClient(create_app(settings, ocr_client=fake_ocr_client(settings, service))) as client:
        job_id = process(client, goal="accessible").json()["result"]["job_id"]
        response = client.get(f"/api/ocr/media/{job_id}/picture_1.png")
    assert response.status_code == 200 and response.content == picture_png()
    assert f"/media/{job_id}/picture_1.png" in service.media_requests


def test_a_wrong_key_is_reported_as_a_gateway_error():
    service = FakeOcrService(api_key="right")
    settings = make_settings(ocr_service_api_key="wrong")
    with UserClient(create_app(settings, ocr_client=fake_ocr_client(settings, service))) as client:
        response = process(client)
    assert response.status_code == 502 and response.json()["error"]["code"] == "ocr_service_auth_failed"


def live_app(handler):
    settings = make_settings(ocr_service_url="http://ocr.test:8088", ocr_service_api_key="k")
    return UserClient(create_app(settings, ocr_client=LiveOcrClient(settings, transport=httpx.MockTransport(handler))))


def live_handler(media_response):
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=load_fixture_json("pictures"))
        return media_response

    return handler, seen


def test_media_request_goes_to_the_service_url_with_the_key():
    handler, seen = live_handler(httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    with live_app(handler) as client:
        process(client)
        response = client.get("/api/ocr/media/mock-pictures-0001/picture_1.png")
    assert response.status_code == 200 and response.content == PNG
    media_request = next(r for r in seen if r.url.path == "/media/mock-pictures-0001/picture_1.png")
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
