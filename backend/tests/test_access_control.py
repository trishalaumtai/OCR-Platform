"""Sign-in, rate limits, the daily page quota and active-job caps (docs/ACCESS_CONTROL.md).

The most important property: a request refused for any of these reasons never reaches the OCR
client: ``build`` returns the fake OCR service, whose ``calls`` counts every document it received.
"""

from __future__ import annotations

import asyncio
import io
import struct
import threading
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.identity import SESSION_COOKIE
from app.services.job_poller import poll_jobs_once
from app.services.live_ocr import LiveOcrClient
from app.services.retention import RetentionSweeper
from app.storage.accounts import Limits

from .conftest import (
    SAMPLE_BYTES, TEST_PASSWORD, UserClient, create_user, fake_ocr_client, follow, make_image, make_pdf, make_settings, run_sql,
)
from .fakes import FakeOcrService


def run(coroutine):
    return asyncio.run(coroutine)


class Clock:
    """Settable UTC time shared by the document and account stores."""

    def __init__(self, start: datetime | None = None):
        self.now = start or datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


class JobClock:
    """Monotonic seconds for the fake OCR service's background jobs."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def build(**overrides):
    """An app connected to its own fake OCR service (``ocr``: its ``calls`` counts the documents it
    received; its background jobs are done 4 s after they start, by ``jobs_clock``) and one clock
    for both stores."""
    settings = make_settings(**overrides)
    jobs_clock = JobClock()
    ocr = FakeOcrService(clock=jobs_clock, job_seconds=4)
    app = create_app(settings, ocr_client=fake_ocr_client(settings, ocr))
    clock = Clock()
    app.state.store._clock = clock
    app.state.accounts._clock = clock
    return app, ocr, clock, jobs_clock


def submit(client, data=None, name="doc.pdf", media="application/pdf", headers=None, **form):
    return follow(client, client.post(
        "/api/ocr/process",
        files={"document": (name, data if data is not None else SAMPLE_BYTES["pdf"], media)},
        data=form,
        headers=headers or {},
    ))


def usage(client) -> dict:
    return client.get("/api/account/usage").json()


def tiff_with_frames(frames: int) -> bytes:
    """A little-endian TIFF with ``frames`` empty image directories chained together."""
    data = bytearray(b"II*\x00" + struct.pack("<I", 8))
    for index in range(frames):
        offset = len(data)
        next_offset = offset + 6 if index < frames - 1 else 0
        data += struct.pack("<H", 0) + struct.pack("<I", next_offset)
    return bytes(data) + b"\x00" * 32


# ── Sign-in ─────────────────────────────────────────────────────────────────

PROTECTED = [
    ("POST", "/api/ocr/process"),
    ("GET", "/api/ocr/jobs"),
    ("GET", "/api/ocr/jobs/abc123"),
    ("GET", "/api/ocr/jobs/abc123/file"),
    ("PUT", "/api/ocr/jobs/abc123/corrections"),
    ("DELETE", "/api/ocr/jobs/abc123"),
    ("GET", "/api/ocr/media/abc123/picture_1.png"),
    ("GET", "/api/assistant/status"),
    ("POST", "/api/assistant/chat"),
    ("GET", "/api/account/usage"),
    ("GET", "/api/auth/me"),
]


@pytest.mark.parametrize("method, path", PROTECTED)
def test_every_private_route_needs_a_signed_in_user(method, path):
    app, ocr, _, _ = build()
    with TestClient(app) as anonymous:
        kwargs = {}
        if path == "/api/ocr/process":
            kwargs["files"] = {"document": ("a.pdf", SAMPLE_BYTES["pdf"], "application/pdf")}
        elif method in ("POST", "PUT"):
            kwargs["json"] = {}
        response = anonymous.request(method, path, **kwargs)
    assert response.status_code == 401 and response.json()["error"]["code"] == "auth_required"
    assert ocr.calls == 0


def test_public_routes_stay_public():
    app, _, _, _ = build()
    with TestClient(app) as anonymous:
        assert anonymous.get("/api/health").status_code == 200
        assert anonymous.get("/api/ocr/options").status_code == 200


def test_there_is_no_public_sign_up():
    app, _, _, _ = build()
    with TestClient(app) as anonymous:
        for path in ("/api/auth/register", "/api/auth/signup", "/api/users"):
            assert anonymous.post(path, json={"username": "x", "password": "y"}).status_code in (404, 405)


def test_sign_in_sets_an_http_only_session_cookie_and_stores_only_hashes():
    app, _, _, _ = build()
    username = create_user(app)
    with TestClient(app, base_url="https://testserver") as browser:
        response = browser.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
        assert response.status_code == 200 and response.json()["username"] == username
        cookie = response.headers["set-cookie"]
        assert cookie.startswith(f"{SESSION_COOKIE}=") and "HttpOnly" in cookie and "Path=/api" in cookie
        assert "samesite=lax" in cookie.lower()
        assert browser.get("/api/auth/me").json()["username"] == username
        token = browser.cookies[SESSION_COOKIE]
    password_hash = run_sql(app, "SELECT password_hash FROM users")[0]["password_hash"]
    stored_tokens = [row["token_hash"] for row in run_sql(app, "SELECT token_hash FROM sessions")]
    assert password_hash.startswith("$argon2id$") and TEST_PASSWORD not in password_hash
    assert token not in stored_tokens and len(stored_tokens) == 1


def test_wrong_password_and_unknown_user_get_the_same_answer():
    app, _, _, _ = build()
    username = create_user(app)
    with TestClient(app) as browser:
        wrong = browser.post("/api/auth/login", json={"username": username, "password": "nope nope nope"})
        unknown = browser.post("/api/auth/login", json={"username": "nobody-here", "password": "nope nope nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "set-cookie" not in wrong.headers


def test_sign_out_ends_the_session_on_the_server():
    app, _, _, _ = build()
    with UserClient(app) as browser:
        token = browser.cookies[SESSION_COOKIE]
        assert browser.post("/api/auth/logout").status_code == 204
    with TestClient(app, base_url="https://testserver", cookies={SESSION_COOKIE: token}) as replay:
        assert replay.get("/api/auth/me").status_code == 401  # the old cookie is worthless now


def test_signing_in_again_replaces_the_previous_session():
    app, _, _, _ = build()
    with UserClient(app) as browser:
        first = browser.cookies[SESSION_COOKIE]
        browser.post("/api/auth/login", json={"username": browser.username, "password": TEST_PASSWORD})
        assert browser.cookies[SESSION_COOKIE] != first
    with TestClient(app, base_url="https://testserver", cookies={SESSION_COOKIE: first}) as replay:
        assert replay.get("/api/auth/me").status_code == 401


def test_sessions_expire():
    app, _, clock, _ = build(auth_session_hours=1)
    with UserClient(app) as browser:
        clock.advance(minutes=59)
        assert browser.get("/api/auth/me").status_code == 200
        clock.advance(minutes=2)
        assert browser.get("/api/auth/me").json()["error"]["code"] == "auth_required"


def test_a_disabled_user_is_signed_out_and_cannot_sign_in_or_process():
    app, ocr, _, _ = build()
    with UserClient(app) as browser:
        assert app.state.accounts.set_active(browser.username, False)
        assert submit(browser).status_code == 401  # all sessions ended
        again = browser.post("/api/auth/login", json={"username": browser.username, "password": TEST_PASSWORD})
        assert again.status_code == 403 and again.json()["error"]["code"] == "account_disabled"
    assert ocr.calls == 0


def test_a_new_password_ends_existing_sessions():
    from app.services.identity import hash_password

    app, _, _, _ = build()
    with UserClient(app) as browser:
        app.state.accounts.set_password(browser.username, hash_password("a brand new password"))
        assert browser.get("/api/auth/me").status_code == 401


def test_sign_in_attempts_are_rate_limited():
    app, _, clock, _ = build(login_rate_limit_per_minute=3)
    username = create_user(app)
    with TestClient(app) as browser:
        answers = [
            browser.post("/api/auth/login", json={"username": username, "password": "wrong wrong"}).status_code
            for _ in range(3)
        ]
        blocked = browser.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
        assert answers == [401, 401, 401]
        assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "login_rate_limited"
        assert int(blocked.headers["retry-after"]) >= 1
        clock.advance(seconds=61)
        assert browser.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD}).status_code == 200


def test_guessing_one_account_from_many_addresses_is_still_limited():
    app, _, _, _ = build(login_rate_limit_per_minute=2)
    username = create_user(app)
    codes = []
    for n in range(3):
        with TestClient(app, client=(f"198.51.100.{n}", 1000)) as browser:
            codes.append(browser.post("/api/auth/login", json={"username": username, "password": "wrong wrong"}).status_code)
    assert codes == [401, 401, 429]


def test_writes_from_other_sites_are_refused():
    app, ocr, _, _ = build(cors_origins="http://localhost:5173")
    with UserClient(app) as browser:
        evil = submit(browser, headers={"Origin": "https://evil.example"})
        assert evil.status_code == 403 and evil.json()["error"]["code"] == "origin_not_allowed"
        login = browser.post(
            "/api/auth/login", json={"username": "x", "password": "y"}, headers={"Origin": "https://evil.example"}
        )
        assert login.status_code == 403
        assert ocr.calls == 0
        assert submit(browser, headers={"Origin": "http://localhost:5173"}).status_code == 200
    assert ocr.calls == 1


def test_documents_from_the_anonymous_period_belong_to_nobody():
    app, _, _, _ = build()
    store = app.state.store
    run(store.create_job(store.new_job("legacy-job", owner="3f9e" * 8, status="done", result={})))
    with UserClient(app) as browser:
        assert browser.get("/api/ocr/jobs").json() == []
        assert browser.get("/api/ocr/jobs/legacy-job").status_code == 404
    assert run(store.get_job("legacy-job"))["owner"] == "3f9e" * 8  # left untouched, expires normally


# ── Rate limits ─────────────────────────────────────────────────────────────


def test_per_user_limit_boundary_and_window():
    app, ocr, clock, _ = build(ocr_user_rate_limit_per_minute=3)
    with UserClient(app) as browser:
        assert [submit(browser).status_code for _ in range(3)] == [200, 200, 200]
        blocked = submit(browser)
        assert blocked.status_code == 429
        body = blocked.json()["error"]
        assert body["code"] == "user_rate_limited" and body["details"]["limit"] == 3
        assert 1 <= int(blocked.headers["retry-after"]) <= 60
        assert ocr.calls == 3
        clock.advance(seconds=61)
        assert submit(browser).status_code == 200
    assert ocr.calls == 4


def test_the_user_limit_follows_the_user_across_addresses():
    app, ocr, _, _ = build(ocr_user_rate_limit_per_minute=2)
    username = create_user(app)
    codes = []
    for n in range(3):
        with UserClient(app, username=username, client=(f"192.0.2.{n}", 1000)) as browser:
            codes.append(submit(browser).status_code)
    assert codes == [200, 200, 429] and ocr.calls == 2


def test_the_ip_limit_counts_every_user_behind_one_address():
    app, ocr, _, _ = build(ocr_ip_rate_limit_per_minute=3)
    with UserClient(app) as alice, UserClient(app) as bob:
        codes = [submit(alice).status_code, submit(bob).status_code, submit(alice).status_code, submit(bob).status_code]
        blocked = submit(bob)
    assert codes == [200, 200, 200, 429] and blocked.json()["error"]["code"] == "ip_rate_limited"
    assert ocr.calls == 3


def test_a_forged_forwarding_header_does_not_dodge_the_ip_limit():
    app, ocr, _, _ = build(ocr_ip_rate_limit_per_minute=2)  # no trusted proxy configured
    with UserClient(app, client=("203.0.113.50", 1000)) as browser:
        codes = [
            submit(browser, headers={"X-Forwarded-For": f"10.9.9.{n}", "X-Real-IP": f"10.8.8.{n}", "Forwarded": f"for=10.7.7.{n}"}).status_code
            for n in range(3)
        ]
    assert codes == [200, 200, 429] and ocr.calls == 2


def test_a_trusted_proxy_passes_on_the_real_client_address():
    app, ocr, _, _ = build(ocr_ip_rate_limit_per_minute=1, trusted_proxy_ips="10.0.0.0/24")
    with UserClient(app, client=("10.0.0.5", 1000)) as via_proxy:
        # Two different clients behind the proxy: separate buckets.
        assert submit(via_proxy, headers={"X-Forwarded-For": "203.0.113.1"}).status_code == 200
        assert submit(via_proxy, headers={"X-Forwarded-For": "203.0.113.2"}).status_code == 200
        # A client prepending a fake address: the proxy appends the real one, which is what counts.
        assert submit(via_proxy, headers={"X-Forwarded-For": "1.1.1.1, 203.0.113.1"}).status_code == 429
    assert ocr.calls == 2


# ── Daily page quota ────────────────────────────────────────────────────────


def test_quota_is_counted_in_pages_read_by_the_server():
    app, ocr, _, _ = build(ocr_daily_page_quota=10)
    with UserClient(app) as browser:
        assert submit(browser, make_pdf(3)).status_code == 200
        # A page count sent by the browser is ignored.
        assert submit(browser, make_pdf(4), page_count="1", pages="1").status_code == 200
        assert usage(browser) | {"resets_at": None} == {
            "daily_page_limit": 10, "pages_used": 7, "pages_remaining": 3, "resets_at": None,
            "active_jobs": 0, "active_job_limit": 1000, "queued_jobs": 0,
        }
        refused = submit(browser, make_pdf(4))
        assert refused.status_code == 429 and int(refused.headers["retry-after"]) > 0
        error = refused.json()["error"]
        assert error["code"] == "daily_page_quota_exceeded"
        assert error["details"] | {"resets_at": None, "retry_after_seconds": None} == {
            "limit": 10, "used": 7, "requested": 4, "remaining": 3, "resets_at": None, "retry_after_seconds": None,
        }
        assert error["details"]["resets_at"] == "2026-12-10T00:00:00Z"
        assert ocr.calls == 2
        assert submit(browser, make_pdf(3)).status_code == 200
        assert usage(browser)["pages_remaining"] == 0
    assert ocr.calls == 3


def test_refused_uploads_leave_no_file_behind():
    app, _, _, _ = build(ocr_daily_page_quota=2)
    with UserClient(app) as browser:
        assert submit(browser, make_pdf(3)).status_code == 429
    assert list(app.state.file_store.files.glob("*/*")) == []


def test_images_cost_one_page_and_tiffs_one_per_frame():
    app, _, _, _ = build()
    with UserClient(app) as browser:
        assert submit(browser, SAMPLE_BYTES["png"], name="a.png", media="image/png").status_code == 200
        assert usage(browser)["pages_used"] == 1
        assert submit(browser, make_image("tiff", frames=3), name="a.tif", media="image/tiff").status_code == 200
        assert usage(browser)["pages_used"] == 4


@pytest.mark.parametrize(
    "data, name",
    [
        (b"%PDF-1.7\n1 0 obj\n<< >>\nendobj\n%%EOF\n", "broken.pdf"),  # looks like a PDF, has no readable pages
        (b"II*\x00" + b"\x00" * 32, "noframes.tif"),
        (b"II*\x00\x08\x00\x00\x00\x00\x00\x08\x00\x00\x00" + b"\x00" * 32, "loop.tif"),  # an IFD pointing to itself
    ],
)
def test_unknown_page_counts_are_refused_not_guessed(data, name):
    if data == "encrypted":
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(100, 100)
        writer.encrypt("secret", algorithm="RC4-128")
        buffer = io.BytesIO()
        writer.write(buffer)
        data = buffer.getvalue()
    app, ocr, _, _ = build()
    media = "application/pdf" if name.endswith(".pdf") else "image/tiff"
    with UserClient(app) as browser:
        response = submit(browser, data, name=name, media=media)
        assert response.status_code == 422 and response.json()["error"]["code"] == "page_count_unknown"
        assert usage(browser)["pages_used"] == 0
    assert ocr.calls == 0


def test_password_protected_pdfs_ask_for_the_password_and_charge_nothing():
    """(Unlocking itself: tests/test_pdf_password.py.)"""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt("secret", algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    app, ocr, _, _ = build()
    with UserClient(app) as browser:
        response = submit(browser, buffer.getvalue(), name="locked.pdf", media="application/pdf")
        assert response.status_code == 422 and response.json()["error"]["code"] == "pdf_password_required"
        assert usage(browser)["pages_used"] == 0
    assert ocr.calls == 0


def test_the_quota_resets_at_midnight_utc():
    app, _, clock, _ = build(ocr_daily_page_quota=3)
    clock.now = datetime(2026, 12, 9, 23, 59, tzinfo=timezone.utc)
    with UserClient(app) as browser:
        assert submit(browser, make_pdf(3)).status_code == 200
        assert submit(browser).status_code == 429
        clock.advance(minutes=2)
        assert usage(browser)["pages_used"] == 0 and usage(browser)["resets_at"] == "2026-12-11T00:00:00Z"
        assert submit(browser).status_code == 200


def test_deleting_or_expiring_documents_gives_no_pages_back():
    app, _, clock, _ = build(ocr_daily_page_quota=5, retention_hours=1)
    with UserClient(app) as browser:
        first = submit(browser, make_pdf(2)).json()
        submit(browser, make_pdf(2))
        assert browser.delete(f"/api/ocr/jobs/{first['job_id']}").status_code == 200
        assert usage(browser)["pages_used"] == 4
        clock.advance(hours=2)  # the other document expires and the sweeper removes it
        summary = run(RetentionSweeper(app.state.store, app.state.file_store, app.state.settings, app.state.accounts).sweep_once())
        assert summary["expired_jobs_deleted"] == 1
        assert browser.get("/api/ocr/jobs").json() == []
        assert usage(browser)["pages_used"] == 4
        assert submit(browser, make_pdf(2)).status_code == 429


def test_quota_and_accounts_survive_a_restart():
    app, _, clock, _ = build(ocr_daily_page_quota=5)
    with UserClient(app) as browser:
        submit(browser, make_pdf(3))
        cookies = dict(browser.cookies)
    restarted = create_app(make_settings(data_dir=app.state.settings.data_dir, ocr_daily_page_quota=5))
    # The same (fixed) time after the restart: otherwise the result would depend on today's date.
    restarted.state.store._clock = restarted.state.accounts._clock = clock
    with UserClient(restarted, cookies=cookies, base_url="https://testserver") as browser:
        assert usage(browser)["pages_used"] == 3  # same session, same usage
        assert submit(browser, make_pdf(3)).json()["error"]["code"] == "daily_page_quota_exceeded"


# ── Queue and concurrency (services/dispatcher.py) ──────────────────────────


def wait_until(condition, timeout=5.0):
    """The dispatcher runs in the app's event loop: wait for it to catch up."""
    import time

    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting")
        time.sleep(0.005)


def statuses(app) -> list[str]:
    return sorted(row["status"] for row in run_sql(app, "SELECT body->>'status' AS status FROM documents"))


def upload_raw(browser, name="doc.pdf", **form):
    """Upload without waiting for the answer: the job is queued (202). ``long_document.pdf`` becomes
    a background job at the (fake) OCR service."""
    return browser.post(
        "/api/ocr/process", files={"document": (name, SAMPLE_BYTES["pdf"], "application/pdf")}, data=form
    )


def test_documents_over_the_per_user_cap_wait_in_the_queue_then_start_automatically():
    app, ocr, _, jobs_clock = build(ocr_max_active_jobs_per_user=2)
    with UserClient(app) as browser:
        answers = [upload_raw(browser, "long_document.pdf") for _ in range(3)]
        assert [a.status_code for a in answers] == [202, 202, 202]  # accepted at once, never refused
        assert {a.json()["status"] for a in answers} == {"queued"}
        wait_until(lambda: statuses(app) == ["processing", "processing", "queued"])
        assert ocr.calls == 2
        assert usage(browser)["active_jobs"] == 2 and usage(browser)["queued_jobs"] == 1
        jobs_clock.now += 10  # the service finishes the first two; reading one frees its slot
        assert browser.get(answers[0].json()["poll_url"]).status_code == 200
        wait_until(lambda: ocr.calls == 3)  # the next document started without anyone asking
        assert usage(browser)["queued_jobs"] == 0


def test_short_documents_hold_a_slot_only_while_processing():
    app, ocr, _, _ = build(ocr_max_active_jobs_per_user=1)
    with UserClient(app) as browser:
        assert [submit(browser).status_code for _ in range(3)] == [200, 200, 200]
        assert usage(browser)["active_jobs"] == 0 and ocr.calls == 3


def test_deleting_a_running_job_does_not_free_its_slot():
    app, ocr, _, jobs_clock = build(ocr_max_active_jobs_per_user=1)
    with UserClient(app) as browser:
        job = upload_raw(browser, "long_document.pdf").json()
        wait_until(lambda: ocr.calls == 1 and statuses(app) == ["processing"])
        assert browser.delete(f"/api/ocr/jobs/{job['job_id']}").status_code == 200
        # The OCR service is still working on it (there is no cancel), so the slot stays taken
        # and the next document waits.
        assert upload_raw(browser, "long_document.pdf").status_code == 202
        settings = app.state.settings
        assert run(poll_jobs_once(app.state.ocr_client, app.state.store, settings, app.state.accounts))["slots_freed"] == 0
        assert ocr.calls == 1 and statuses(app) == ["queued"]
        jobs_clock.now += 10  # the service finishes it
        assert run(poll_jobs_once(app.state.ocr_client, app.state.store, settings, app.state.accounts))["slots_freed"] == 1
        app.state.dispatcher.notify()
        wait_until(lambda: ocr.calls == 2)


def test_a_global_cap_limits_everyone_together():
    app, ocr, _, _ = build(ocr_max_active_jobs_global=1)
    with UserClient(app) as alice, UserClient(app) as bob:
        assert upload_raw(alice, "long_document.pdf").status_code == 202
        wait_until(lambda: ocr.calls == 1)
        waiting = upload_raw(bob, "long_document.pdf")
        assert waiting.status_code == 202 and waiting.json()["status"] == "queued"
        app.state.dispatcher.notify()
        assert ocr.calls == 1 and statuses(app) == ["processing", "queued"]


def test_one_users_big_batch_does_not_hold_back_another_user():
    app, ocr, _, _ = build(ocr_max_active_jobs_per_user=1, ocr_max_active_jobs_global=2)
    with UserClient(app) as alice, UserClient(app) as bob:
        for _ in range(3):
            upload_raw(alice, "long_document.pdf")
        wait_until(lambda: ocr.calls == 1)
        upload_raw(bob, "long_document.pdf")  # queued after all of alice's documents
        wait_until(lambda: ocr.calls == 2)  # ...but starts before them: alice already has her one slot
        assert usage(alice)["active_jobs"] == 1 and usage(alice)["queued_jobs"] == 2
        assert usage(bob)["active_jobs"] == 1


def test_the_queue_per_user_is_bounded():
    app, ocr, _, _ = build(max_queued_jobs_per_user=2, ocr_max_active_jobs_per_user=1)
    with UserClient(app) as browser:
        assert [upload_raw(browser, "long_document.pdf").status_code for _ in range(2)] == [202, 202]
        refused = upload_raw(browser, "long_document.pdf")
        assert refused.status_code == 429 and refused.json()["error"]["code"] == "queue_full"
        assert refused.json()["error"]["details"] | {"retry_after_seconds": None} == {
            "limit": 2, "open": 2, "retry_after_seconds": None,
        }
        assert usage(browser)["pages_used"] == 2  # the refused one was not charged
    assert len(list(app.state.file_store.files.glob("*/*"))) == 2


def test_slots_of_requests_cut_off_by_a_restart_are_freed_after_the_request_limit():
    app, _, clock, _ = build(ocr_request_timeout=30, dispatcher_enabled=False)
    accounts = app.state.accounts
    job = app.state.store.new_job("sync-1", owner="user:u1", user_id="u1", file={"size_bytes": 1})
    reservation = run(accounts.reserve(user_id="u1", owner="user:u1", pages=1, limits=Limits(10, 1, None), job_document=job, idem_key=None))
    assert reservation.status == "reserved"
    assert run(accounts.claim_next(Limits(10, 1, None)))["id"] == "sync-1"  # was being sent when the process died
    poll = lambda: run(poll_jobs_once(app.state.ocr_client, app.state.store, app.state.settings, accounts))  # noqa: E731
    assert poll()["slots_freed"] == 0  # might still be running
    clock.advance(seconds=91)
    assert poll()["slots_freed"] == 1


# ── What a failure costs ────────────────────────────────────────────────────


def live_app(handler, **overrides):
    settings = make_settings(ocr_service_url="http://ocr.test:8088", **overrides)
    app = create_app(settings, ocr_client=LiveOcrClient(settings, transport=httpx.MockTransport(handler)))
    return app


def test_nothing_is_charged_when_the_service_was_never_reached():
    def refuse_connection(request):
        raise httpx.ConnectError("connection refused", request=request)

    with UserClient(live_app(refuse_connection)) as browser:
        assert submit(browser, make_pdf(2)).json()["error"]["code"] == "ocr_service_unreachable"
        assert usage(browser) | {"resets_at": None} == usage(browser) | {"resets_at": None, "pages_used": 0, "active_jobs": 0}


def test_pages_stay_charged_when_the_service_got_the_document():
    with UserClient(live_app(lambda request: httpx.Response(500, text="boom"))) as browser:
        assert submit(browser, make_pdf(2)).status_code == 502
        assert usage(browser)["pages_used"] == 2 and usage(browser)["active_jobs"] == 0


def test_after_a_timeout_the_slot_stays_taken_because_the_service_may_still_be_working():
    def too_slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with UserClient(live_app(too_slow)) as browser:
        assert submit(browser).status_code == 504
        assert usage(browser)["pages_used"] == 1 and usage(browser)["active_jobs"] == 1


# ── Repeated submissions ────────────────────────────────────────────────────


def test_a_retried_submission_returns_the_first_job_instead_of_running_again():
    app, ocr, _, _ = build()
    key = {"Idempotency-Key": "retry-key-12345"}
    with UserClient(app) as browser:
        first = submit(browser, make_pdf(2), headers=key).json()
        again = submit(browser, make_pdf(2), headers=key)
        assert again.status_code == 200 and again.json()["job_id"] == first["job_id"]
        assert ocr.calls == 1 and usage(browser)["pages_used"] == 2
        assert len(browser.get("/api/ocr/jobs").json()) == 1
        other = submit(browser, make_pdf(2), headers={"Idempotency-Key": "another-key-123"}).json()
        assert other["job_id"] != first["job_id"] and ocr.calls == 2


def test_another_user_cannot_reuse_someone_elses_key():
    app, ocr, _, _ = build()
    key = {"Idempotency-Key": "shared-key-12345"}
    with UserClient(app) as alice, UserClient(app) as bob:
        first = submit(alice, headers=key).json()
        second = submit(bob, headers=key).json()
    assert first["job_id"] != second["job_id"] and ocr.calls == 2


# ── Races (two requests at the same moment) ─────────────────────────────────


def _race(accounts, store, attempts):
    barrier = threading.Barrier(len(attempts))
    outcomes = []

    def one(user_id, pages, limits):
        barrier.wait()
        job = store.new_job(uuid.uuid4().hex, owner=f"user:{user_id}", user_id=user_id, file={"size_bytes": 1})
        outcomes.append(
            asyncio.run(accounts.reserve(user_id=user_id, owner=f"user:{user_id}", pages=pages, limits=limits, job_document=job, idem_key=None)).status
        )

    threads = [threading.Thread(target=one, args=attempt) for attempt in attempts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return sorted(outcomes)


def test_two_requests_cannot_both_take_the_last_pages():
    app, _, _, _ = build()
    for _ in range(5):  # repeat: a race that only loses sometimes still fails the test
        user = f"racer-{_}"
        outcomes = _race(app.state.accounts, app.state.store, [(user, 6, Limits(10, 10, None))] * 2)
        assert outcomes == ["quota", "reserved"]
        assert run_sql(app, "SELECT SUM(pages) AS n FROM page_charges WHERE user_id = %s", (user,))[0]["n"] == 6


def test_two_dispatch_rounds_cannot_both_take_the_last_slot():
    app, _, _, _ = build(dispatcher_enabled=False)
    accounts, store = app.state.accounts, app.state.store
    for round_ in range(5):
        user = f"slot-racer-{round_}"
        for _ in range(3):
            job = store.new_job(uuid.uuid4().hex, owner=f"user:{user}", user_id=user, file={"size_bytes": 1})
            run(accounts.reserve(user_id=user, owner=f"user:{user}", pages=1, limits=Limits(100, 1, None), job_document=job, idem_key=None))
        barrier = threading.Barrier(3)
        claimed = []

        def claim():
            barrier.wait()
            claimed.append(asyncio.run(accounts.claim_next(Limits(100, 1, None))))

        threads = [threading.Thread(target=claim) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert len([job for job in claimed if job]) == 1


# ── The assistant has its own limit ─────────────────────────────────────────


def test_the_assistant_is_rate_limited_separately_from_the_page_quota():
    app, _, _, _ = build(llm_enabled=True, assistant_rate_limit_per_minute=2, ocr_daily_page_quota=1)
    body = {"message": "What is OCR?", "language": "en", "history": []}
    with UserClient(app) as browser:
        codes = [browser.post("/api/assistant/chat", json=body).status_code for _ in range(3)]
        assert usage(browser)["pages_used"] == 0
        assert submit(browser).status_code == 200  # chatting used none of the page quota
    assert codes == [200, 200, 429]


def test_job_documents_record_their_page_cost():
    app, _, _, _ = build()
    with UserClient(app) as browser:
        job = submit(browser, make_pdf(3)).json()
    (row,) = run_sql(app, "SELECT body FROM documents WHERE id = %s", (job["job_id"],))
    assert row["body"]["pages"] == 3
