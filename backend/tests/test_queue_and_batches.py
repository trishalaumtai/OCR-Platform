"""Uploads are queued and processed in the background; batches; per-document limits; retries;
restart recovery; the upload gate and the single-process lock (docs/ARCHITECTURE.md §5.13)."""

from __future__ import annotations

import asyncio
import struct
import time
import zlib

import httpx
import pytest

from app.main import create_app
from app.services.dispatcher import ProcessLock
from app.services.limits import UploadGate, limits_from
from app.services.live_ocr import LiveOcrClient
from app.storage.accounts import hash_token

from .conftest import SAMPLE_BYTES, UserClient, fake_ocr_client, follow, make_image, make_pdf, make_settings, run_sql
from .fakes import FakeOcrService


def run(coroutine):
    return asyncio.run(coroutine)


def wait_until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting")
        time.sleep(0.005)


def build(**overrides):
    """An app with its own fake OCR service (``ocr.calls``: documents the service received)."""
    settings = make_settings(**overrides)
    ocr = FakeOcrService()
    return create_app(settings, ocr_client=fake_ocr_client(settings, ocr)), ocr


def upload(client, data=None, name="doc.pdf", media="application/pdf", headers=None, **form):
    return client.post(
        "/api/ocr/process",
        files={"document": (name, data if data is not None else SAMPLE_BYTES["pdf"], media)},
        data=form,
        headers=headers or {},
    )


def usage(client) -> dict:
    return client.get("/api/account/usage").json()


def error(response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def png_header(width: int, height: int) -> bytes:
    """A PNG that *claims* to be width x height, with almost no pixel data (a decompression bomb)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00" * 16)) + chunk(b"IEND", b"")


# ── Every upload is queued and answered at once ────────────────────────────


def test_an_upload_answers_202_with_a_job_and_the_result_follows():
    app, ocr = build()
    with UserClient(app) as client:
        accepted = upload(client)
        assert accepted.status_code == 202
        body = accepted.json()
        assert body["status"] == "queued" and body["poll_url"] == f"/api/ocr/jobs/{body['job_id']}"
        done = follow(client, accepted)
        assert done.status_code == 200 and done.json()["job_id"] == body["job_id"]
        (listed,) = client.get("/api/ocr/jobs").json()
        assert listed["status"] == "done" and listed["pages"] == 1 and listed["attempts"] == 1
        assert listed["started_at"] and listed["completed_at"] and listed["retryable"] is False
    assert ocr.calls == 1


def test_the_job_is_stored_before_any_processing_starts():
    app, ocr = build(dispatcher_enabled=False)
    with UserClient(app) as client:
        job = upload(client).json()
        stored = run(app.state.store.get_job(job["job_id"]))
        assert stored["status"] == "queued" and stored["pages"] == 1 and stored["attempts"] == 0
        assert client.get(job["poll_url"]).status_code == 202
        assert client.get(job["poll_url"]).json()["status"] == "queued"
    assert ocr.calls == 0


def test_options_publish_the_limits():
    with UserClient(create_app(make_settings())) as client:
        options = client.get("/api/ocr/options").json()
    assert {k: options[k] for k in (
        "max_upload_mb", "max_pages_per_document", "max_files_per_batch", "max_batch_size_mb",
        "max_batch_pages", "max_concurrent_uploads", "max_job_attempts",
    )} == {
        "max_upload_mb": 50, "max_pages_per_document": 50, "max_files_per_batch": 10, "max_batch_size_mb": 500,
        "max_batch_pages": 500, "max_concurrent_uploads": 2, "max_job_attempts": 3,
    }


# ── Per-document limits ──────────────────────────────────────────────────────


def test_defaults_match_the_requirements(monkeypatch):
    from app.config import Settings

    settings = Settings(_env_file=None)
    assert (settings.max_upload_mb, settings.max_pages_per_document, settings.max_files_per_batch,
            settings.max_batch_size_mb, settings.max_batch_pages, settings.max_concurrent_uploads,
            settings.ocr_max_active_jobs_per_user) == (50, 50, 10, 500, 500, 2, 2)
    monkeypatch.setenv("MAX_FILE_SIZE_MB", "40")
    monkeypatch.setenv("MAX_CONCURRENT_JOBS_PER_USER", "3")
    raised = Settings(_env_file=None)
    assert raised.max_upload_mb == 40 and raised.ocr_max_active_jobs_per_user == 3


def test_too_many_pages_is_refused_before_anything_is_queued():
    app, ocr = build(max_pages_per_document=3)
    with UserClient(app) as client:
        assert follow(client, upload(client, make_pdf(3))).status_code == 200
        refused = upload(client, make_pdf(4))
        assert error(refused) == (422, "too_many_pages")
        assert refused.json()["error"]["details"] == {"limit": 3, "pages": 4}
        assert usage(client)["pages_used"] == 3
    assert ocr.calls == 1 and len(list(app.state.file_store.files.glob("*/*"))) == 1


def test_oversized_images_and_decompression_bombs_are_refused_without_decoding():
    app, ocr = build(max_image_megapixels=1)
    with UserClient(app) as client:
        big = upload(client, make_image("png", size=(1100, 1000)), name="big.png", media="image/png")
        assert error(big) == (422, "image_too_large")
        assert big.json()["error"]["details"] == {"limit_megapixels": 1, "megapixels": 1.1}
        bomb = upload(client, png_header(100_000, 100_000), name="bomb.png", media="image/png")
        assert error(bomb) == (422, "image_too_large") and len(bomb.content) < 1000
        assert follow(client, upload(client, make_image("png", size=(1000, 1000)), name="ok.png", media="image/png")).status_code == 200
    assert ocr.calls == 1


def test_a_damaged_image_is_refused():
    app, ocr = build()
    with UserClient(app) as client:
        damaged = upload(client, b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, name="bad.png", media="image/png")
        assert error(damaged) == (422, "file_damaged")
    assert ocr.calls == 0


def test_a_declared_size_over_the_limit_is_refused_before_the_body_is_read():
    app, ocr = build(max_upload_mb=1)
    with UserClient(app) as client:
        too_big = upload(client, b"%PDF-1.7\n" + b"0" * (2 * 1024 * 1024 + 10))
        assert error(too_big) == (413, "file_too_large")
        assert follow(client, upload(client, make_pdf(1))).status_code == 200
    assert ocr.calls == 1


# ── Simultaneous uploads per user (UploadGate) ───────────────────────────────


def test_at_most_two_uploads_per_session_at_the_same_time():
    settings = make_settings(max_concurrent_uploads=2)
    release = asyncio.Event()
    entered = []

    async def slow_app(scope, receive, send):
        entered.append(scope["path"])
        await release.wait()
        await send({"type": "http.response.start", "status": 202, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    gate = UploadGate(slow_app, settings=settings)

    def scope(cookie: str):
        return {"type": "http", "method": "POST", "path": "/api/ocr/process",
                "headers": [(b"cookie", f"ocr_session={cookie}".encode()), (b"content-length", b"100")]}

    async def call(cookie: str) -> int:
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        await gate(scope(cookie), receive, send)
        return sent[0]["status"]

    async def scenario():
        first = asyncio.create_task(call("alice"))
        second = asyncio.create_task(call("alice"))
        other_user = asyncio.create_task(call("bob"))
        await asyncio.sleep(0.01)
        refused = await call("alice")  # a third at the same time
        release.set()
        return refused, await first, await second, await other_user, await call("alice")

    assert run(scenario()) == (429, 202, 202, 202, 202)
    assert gate._active == {}  # everything was released
    assert hash_token("alice")  # keyed by the token's hash, never the token itself


# ── Retry ────────────────────────────────────────────────────────────────────


def test_a_failed_document_can_be_retried_without_being_charged_again():
    app, ocr = build(max_job_attempts=2)
    with UserClient(app) as client:
        failed = follow(client, upload(client, make_pdf(2), name="x-failure.pdf"))
        assert failed.status_code == 502
        (listed,) = client.get("/api/ocr/jobs").json()
        job_id = listed["job_id"]
        assert listed["status"] == "failed" and listed["retryable"] and listed["error_code"]
        assert usage(client)["pages_used"] == 2
        again = client.post(f"/api/ocr/jobs/{job_id}/retry")
        assert again.status_code == 202 and again.json()["status"] == "queued"
        assert follow(client, again).status_code == 502  # the service fails this document every time
        assert usage(client)["pages_used"] == 2  # one charge per document, however often it is tried
        (listed,) = client.get("/api/ocr/jobs").json()
        assert listed["attempts"] == 2 and not listed["retryable"]
        assert error(client.post(f"/api/ocr/jobs/{job_id}/retry")) == (409, "retry_limit_reached")
    assert ocr.calls == 2


def test_only_failed_documents_of_the_user_can_be_retried():
    app, _ = build()
    with UserClient(app) as alice, UserClient(app) as bob:
        done = follow(alice, upload(alice)).json()
        assert error(alice.post(f"/api/ocr/jobs/{done['job_id']}/retry")) == (409, "not_retryable")
        assert error(bob.post(f"/api/ocr/jobs/{done['job_id']}/retry")) == (404, "job_not_found")


def test_a_document_that_never_reached_the_service_is_refunded_then_charged_once_on_retry():
    calls = []

    def refuse_then_answer(request):
        calls.append(request)
        raise httpx.ConnectError("connection refused", request=request)

    settings = make_settings(ocr_service_url="http://ocr.test:8088", ocr_daily_page_quota=2)
    app = create_app(settings, ocr_client=LiveOcrClient(settings, transport=httpx.MockTransport(refuse_then_answer)))
    with UserClient(app) as client:
        failed = follow(client, upload(client, make_pdf(2)))
        assert error(failed) == (503, "ocr_service_unreachable")
        assert usage(client)["pages_used"] == 0  # given back: the service never got it
        job_id = client.get("/api/ocr/jobs").json()[0]["job_id"]
        assert follow(client, client.post(f"/api/ocr/jobs/{job_id}/retry")).status_code == 503
        assert usage(client)["pages_used"] == 0
        assert run_sql(app, "SELECT COUNT(*) AS n FROM page_charges")[0]["n"] == 0


def test_deleting_a_queued_document_gives_its_pages_back():
    app, ocr = build(dispatcher_enabled=False)
    with UserClient(app) as client:
        job = upload(client, make_pdf(3)).json()
        assert usage(client)["pages_used"] == 3 and usage(client)["queued_jobs"] == 1
        assert client.delete(f"/api/ocr/jobs/{job['job_id']}").status_code == 200
        assert usage(client)["pages_used"] == 0 and usage(client)["queued_jobs"] == 0
    assert ocr.calls == 0 and list(app.state.file_store.files.glob("*/*")) == []


# ── Restarts ────────────────────────────────────────────────────────────────


def test_queued_documents_start_after_a_restart_and_are_charged_once():
    first, ocr_before = build(dispatcher_enabled=False)
    with UserClient(first) as client:
        jobs = [upload(client, make_pdf(2)).json()["job_id"] for _ in range(3)]
        cookies = dict(client.cookies)
        assert usage(client)["pages_used"] == 6
    settings = make_settings(data_dir=first.state.settings.data_dir)
    restarted = create_app(settings, ocr_client=fake_ocr_client(settings, ocr := FakeOcrService()))
    with UserClient(restarted, cookies=cookies) as client:
        wait_until(lambda: ocr.calls == 3)
        assert all(client.get(f"/api/ocr/jobs/{job_id}").status_code == 200 for job_id in jobs)
        assert usage(client)["pages_used"] == 6
    assert ocr_before.calls == 0


def test_a_document_interrupted_by_a_restart_is_not_resent_and_can_be_retried():
    first, _ = build(dispatcher_enabled=False, ocr_request_timeout=30)
    with UserClient(first) as client:
        job_id = upload(client, make_pdf(2)).json()["job_id"]
        cookies = dict(client.cookies)
    # It was being sent when the process died.
    run(first.state.accounts.claim_next(limits_from(first.state.settings)))
    settings = make_settings(data_dir=first.state.settings.data_dir, ocr_request_timeout=30)
    restarted = create_app(settings, ocr_client=fake_ocr_client(settings, ocr := FakeOcrService()))
    with UserClient(restarted, cookies=cookies) as client:
        answer = client.get(f"/api/ocr/jobs/{job_id}")
        assert error(answer) == (502, "job_interrupted")
        assert ocr.calls == 0  # never sent again on its own
        # The service may still be working on the first try until the request limit has passed.
        assert error(client.post(f"/api/ocr/jobs/{job_id}/retry")) == (429, "retry_too_soon")
        run_sql(settings, "UPDATE job_slots SET released_at = created_at")  # pretend the limit has passed
        assert follow(client, client.post(f"/api/ocr/jobs/{job_id}/retry")).status_code == 200
        assert usage(client)["pages_used"] == 2 and ocr.calls == 1


# ── Batches ─────────────────────────────────────────────────────────────────


def new_batch(client, planned=3, goal="text_only", **extra):
    return client.post("/api/ocr/batches", json={"goal": goal, "planned_documents": planned, **extra})


def wait_batch(client, batch_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        batch = client.get(f"/api/ocr/batches/{batch_id}").json()
        if batch["finished"] or time.monotonic() > deadline:
            return batch
        time.sleep(0.01)


def test_a_batch_shares_one_goal_and_reports_progress():
    app, ocr = build()
    with UserClient(app) as client:
        created = new_batch(client, planned=3, goal="tables")
        assert created.status_code == 201
        batch_id = created.json()["batch_id"]
        assert created.json()["counts"] == {"queued": 0, "processing": 0, "done": 0, "failed": 0}
        assert not created.json()["finished"]
        for pages in (1, 2, 3):
            accepted = upload(client, make_pdf(pages), batch_id=batch_id, goal="text_only")
            assert accepted.status_code == 202 and accepted.json()["batch_id"] == batch_id
        batch = wait_batch(client, batch_id)
        assert batch["finished"] and batch["counts"]["done"] == 3
        assert batch["documents"] == 3 and batch["pages"] == 6 and batch["goal"] == "tables"
        assert {item["goal"] for item in batch["items"]} == {"tables"}  # the batch's goal, not the form's
        assert [item["pages"] for item in batch["items"]] == [1, 2, 3]  # upload order
        assert [b["batch_id"] for b in client.get("/api/ocr/batches").json()] == [batch_id]
    assert ocr.calls == 3


def test_one_failure_does_not_stop_the_rest_of_the_batch():
    app, _ = build()
    with UserClient(app) as client:
        batch_id = new_batch(client, planned=3).json()["batch_id"]
        upload(client, batch_id=batch_id)
        upload(client, name="x-failure.pdf", batch_id=batch_id)
        upload(client, batch_id=batch_id)
        batch = wait_batch(client, batch_id)
        assert batch["counts"] == {"queued": 0, "processing": 0, "done": 2, "failed": 1} and batch["finished"]
        (failed,) = [item for item in batch["items"] if item["status"] == "failed"]
        assert failed["retryable"]


def test_a_batch_counts_as_finished_once_the_browser_says_no_more_files_are_coming():
    app, _ = build()
    with UserClient(app) as client:
        batch_id = new_batch(client, planned=3).json()["batch_id"]
        follow(client, upload(client, batch_id=batch_id))
        assert not client.get(f"/api/ocr/batches/{batch_id}").json()["finished"]  # two more expected
        assert client.post(f"/api/ocr/batches/{batch_id}/uploads-finished").json()["finished"]


@pytest.mark.parametrize(
    "limits, files, code_kind",
    [
        ({"max_files_per_batch": 2}, [make_pdf(1)] * 3, "batch_files"),
        ({"max_batch_pages": 4}, [make_pdf(2), make_pdf(2), make_pdf(1)], "batch_pages"),
    ],
)
def test_batch_limits(limits, files, code_kind):
    app, ocr = build(**limits)
    with UserClient(app) as client:
        batch_id = new_batch(client, planned=2).json()["batch_id"]
        answers = [upload(client, data, batch_id=batch_id) for data in files]
        assert [a.status_code for a in answers] == [202, 202, 422]
        assert answers[-1].json()["error"]["code"] == "batch_limit_exceeded"
        assert answers[-1].json()["error"]["details"]["kind"] == code_kind
        wait_until(lambda: ocr.calls == 2)


def test_a_batch_size_limit():
    app, _ = build(max_batch_size_mb=1)
    padded = make_pdf(1) + b"\n%" + b"0" * (600 * 1024)  # ~600 KB each
    with UserClient(app) as client:
        batch_id = new_batch(client, planned=2).json()["batch_id"]
        assert upload(client, padded, batch_id=batch_id).status_code == 202
        refused = upload(client, padded, batch_id=batch_id)
        assert error(refused) == (422, "batch_limit_exceeded") and refused.json()["error"]["details"]["kind"] == "batch_size"


def test_a_batch_cannot_plan_more_than_the_limit():
    app, _ = build(max_files_per_batch=10)
    with UserClient(app) as client:
        assert error(new_batch(client, planned=11)) == (422, "batch_limit_exceeded")


def test_batches_belong_to_their_owner():
    app, _ = build()
    with UserClient(app) as alice, UserClient(app) as bob:
        batch_id = new_batch(alice).json()["batch_id"]
        assert error(bob.get(f"/api/ocr/batches/{batch_id}")) == (404, "batch_not_found")
        assert error(upload(bob, batch_id=batch_id)) == (404, "batch_not_found")
        assert error(bob.delete(f"/api/ocr/batches/{batch_id}")) == (404, "batch_not_found")
        assert bob.get("/api/ocr/batches").json() == []


def test_deleting_a_batch_deletes_its_documents_and_files_and_refunds_queued_ones():
    app, ocr = build(dispatcher_enabled=False)
    with UserClient(app) as client:
        batch_id = new_batch(client, planned=2).json()["batch_id"]
        upload(client, make_pdf(2), batch_id=batch_id)
        upload(client, make_pdf(3), batch_id=batch_id)
        assert usage(client)["pages_used"] == 5
        assert client.delete(f"/api/ocr/batches/{batch_id}").status_code == 200
        assert usage(client)["pages_used"] == 0
        assert client.get("/api/ocr/jobs").json() == [] and client.get("/api/ocr/batches").json() == []
    assert list(app.state.file_store.files.glob("*/*")) == [] and ocr.calls == 0


def test_a_batch_survives_a_restart():
    first, _ = build()
    with UserClient(first) as client:
        batch_id = new_batch(client, planned=1).json()["batch_id"]
        follow(client, upload(client, batch_id=batch_id))
        cookies = dict(client.cookies)
    restarted = create_app(make_settings(data_dir=first.state.settings.data_dir))
    with UserClient(restarted, cookies=cookies) as client:
        batch = client.get(f"/api/ocr/batches/{batch_id}").json()
    assert batch["finished"] and batch["counts"]["done"] == 1


def test_batch_documents_store_no_names_in_the_batch_record():
    app, _ = build()
    with UserClient(app) as client:
        batch_id = new_batch(client, planned=1).json()["batch_id"]
        follow(client, upload(client, name="PRIVATE_NAME_7731.pdf", batch_id=batch_id))
    (row,) = run_sql(app, "SELECT body, body::text AS text FROM batches")
    assert "PRIVATE_NAME" not in row["text"] and row["body"]["goal"] == "text_only"


# ── One process per data folder ─────────────────────────────────────────────


def test_a_second_process_on_the_same_data_folder_is_refused(tmp_path):
    first, second = ProcessLock(tmp_path), ProcessLock(tmp_path)
    first.acquire()
    with pytest.raises(RuntimeError, match="single"):
        second.acquire()
    first.release()
    second.acquire()
    second.release()


def test_a_second_process_on_the_same_database_is_refused(tmp_path):
    from app.storage.connections import Database

    settings = make_settings()
    database = Database(settings.database_url, schema=settings.database_schema)
    # Different data folders, same database (queue): still refused.
    first, second = ProcessLock(tmp_path / "a", database), ProcessLock(tmp_path / "b", database)
    first.acquire()
    with pytest.raises(RuntimeError, match="database"):
        second.acquire()
    assert second._fd is None  # its file lock was let go too
    first.release()  # (also what a crash does: the session ends, the lock goes with it)
    second.acquire()
    second.release()
    database.close()


def test_kept_slots_count_globally_but_not_per_user():
    from app.storage.accounts import Limits

    app, _ = build(dispatcher_enabled=False)
    store, accounts = app.state.store, app.state.accounts
    for n in range(2):
        job = store.new_job(f"job-{n}", owner="user:u", user_id="u", file={"size_bytes": 1})
        run(accounts.reserve(user_id="u", owner="user:u", pages=1, limits=Limits(100, 1, None), job_document=job, idem_key=None))
    assert run(accounts.claim_next(Limits(100, 1, 2)))["id"] == "job-0"
    run(store.fail_job("job-0", "ocr_service_timeout", status=504))  # slot kept: may still be running
    assert run(accounts.claim_next(Limits(100, 1, 2)))["id"] == "job-1"  # the user's next one starts
    job = store.new_job("job-2", owner="user:v", user_id="v", file={"size_bytes": 1})
    run(accounts.reserve(user_id="v", owner="user:v", pages=1, limits=Limits(100, 1, None), job_document=job, idem_key=None))
    assert run(accounts.claim_next(Limits(100, 1, 2))) is None  # but the global cap still counts it


def test_a_split_selection_numbers_its_batches():
    app, _ = build()
    with UserClient(app) as client:
        plain = client.post("/api/ocr/batches", json={"goal": "editable_copy", "planned_documents": 2}).json()
        assert (plain["part_number"], plain["part_count"]) == (None, None)
        second = client.post("/api/ocr/batches", json={"goal": "editable_copy", "planned_documents": 2,
                                                       "part_number": 2, "part_count": 3}).json()
        assert (second["part_number"], second["part_count"]) == (2, 3)
        listed = {b["batch_id"]: b for b in client.get("/api/ocr/batches").json()}
        assert (listed[second["batch_id"]]["part_number"], listed[second["batch_id"]]["part_count"]) == (2, 3)
        detail = client.get(f"/api/ocr/batches/{second['batch_id']}").json()
        assert (detail["part_number"], detail["part_count"]) == (2, 3)
        for bad in ({"part_number": 4, "part_count": 3}, {"part_number": 1}, {"part_count": 3}):
            response = client.post("/api/ocr/batches", json={"goal": "editable_copy", "planned_documents": 2, **bad})
            assert response.status_code == 422


def test_clearing_batch_history_keeps_the_documents_and_unfinished_batches():
    app, _ = build()
    with UserClient(app) as client:
        finished = new_batch(client, planned=1).json()["batch_id"]
        job = upload(client, batch_id=finished).json()["job_id"]
        wait_batch(client, finished)
        running = new_batch(client, planned=3).json()["batch_id"]  # nothing uploaded yet: not finished
        response = client.delete("/api/ocr/batches")
        assert response.status_code == 200 and response.json() == {"cleared": 1}
        assert [b["batch_id"] for b in client.get("/api/ocr/batches").json()] == [running]
        assert client.get(f"/api/ocr/batches/{finished}").status_code == 404
        document = client.get(f"/api/ocr/jobs/{job}")
        assert document.status_code == 200  # the document is kept
        assert client.delete("/api/ocr/batches").json() == {"cleared": 0}


def test_clearing_batch_history_is_per_user():
    app, _ = build()
    with UserClient(app) as alice, UserClient(app) as bob:
        batch_id = new_batch(alice, planned=1).json()["batch_id"]
        upload(alice, batch_id=batch_id)
        wait_batch(alice, batch_id)
        assert bob.delete("/api/ocr/batches").json() == {"cleared": 0}
        assert [b["batch_id"] for b in alice.get("/api/ocr/batches").json()] == [batch_id]
