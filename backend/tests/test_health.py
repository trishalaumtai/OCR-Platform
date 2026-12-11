from .conftest import UserClient, make_settings
from app.main import create_app


def test_health_reports_the_ocr_service(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "ocr_mode" not in body
    assert body["live_service_configured"] is True
    assert body["live_service_auth_configured"] is False
    # The fake OCR service's own /health says ok.
    assert body["ocr_service"] == "ready"


def test_health_without_service_url_is_not_configured():
    with UserClient(create_app(make_settings(ocr_service_url=""))) as client:
        body = client.get("/api/health").json()
    assert body["live_service_configured"] is False
    assert body["ocr_service"] == "not_configured"


def test_health_never_exposes_url_or_key(monkeypatch):
    async def fake_probe(settings, transport=None):
        return "ready"

    monkeypatch.setattr("app.routes.health.probe_ocr_service", fake_probe)
    settings = make_settings(ocr_service_url="http://ocr.internal:8088", ocr_service_api_key="super-secret-key")
    with UserClient(create_app(settings)) as client:
        response = client.get("/api/health")
    assert response.json()["ocr_service"] == "ready"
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
    # The page reads export file names and retry delays from these headers on another port.
    exposed = allowed.headers.get("access-control-expose-headers", "").lower()
    assert "content-disposition" in exposed and "retry-after" in exposed
    blocked = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in blocked.headers


def test_secret_is_hidden_in_settings_repr():
    settings = make_settings(ocr_service_api_key="super-secret-key")
    assert "super-secret-key" not in repr(settings)


def test_probe_reports_ready_degraded_and_unreachable():
    import asyncio
    import httpx
    from app.routes import health as h

    def run(handler):
        h._probe_cache.clear()
        s = make_settings(ocr_service_url="http://ocr.internal:8088")
        return asyncio.run(h.probe_ocr_service(s, httpx.MockTransport(handler)))

    assert run(lambda r: httpx.Response(200, json={"status": "ok"})) == "ready"
    assert run(lambda r: httpx.Response(200, json={"status": "degraded"})) == "degraded"
    assert run(lambda r: httpx.Response(500)) == "unreachable"

    def boom(r):
        raise httpx.ConnectError("down")

    assert run(boom) == "unreachable"


def test_probe_is_skipped_without_service_url():
    import asyncio

    from app.routes import health as h

    assert asyncio.run(h.probe_ocr_service(make_settings(ocr_service_url=""))) == "not_configured"
