from .conftest import make_settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_health_reports_mock_mode(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["ocr_mode"] == "mock"
    assert body["live_service_configured"] is False
    assert body["live_service_auth_configured"] is False


def test_health_never_exposes_url_or_key():
    settings = make_settings(
        ocr_mock_mode=False, ocr_service_url="http://ocr.internal:8088", ocr_service_api_key="super-secret-key"
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/health")
    assert response.json()["ocr_mode"] == "live"
    assert response.json()["live_service_configured"] is True
    assert response.json()["live_service_auth_configured"] is True
    assert "super-secret-key" not in response.text
    assert "ocr.internal" not in response.text


def test_openapi_docs_available(client):
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/api/health", "/api/ocr/process", "/api/ocr/options"} <= set(paths)


def test_cors_allows_only_configured_origin(client):
    allowed = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    blocked = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in blocked.headers


def test_secret_is_hidden_in_settings_repr():
    settings = make_settings(ocr_service_api_key="super-secret-key")
    assert "super-secret-key" not in repr(settings)
