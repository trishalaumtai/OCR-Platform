"""Persistence: the PostgreSQL JSON-document store, files on disk, cookie identity, the background
job poller and the retention sweeper, and the endpoints built on them."""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.main import create_app
from app.services.job_poller import poll_jobs_once
from app.services.live_ocr import LiveOcrClient
from app.services.retention import RetentionSweeper
from app.storage.connections import Database
from app.storage.documents import DocumentStore, parse_time

from .conftest import TEST_DATABASE_URL, UserClient, SAMPLE_BYTES, TEST_DATA_DIR, make_settings, follow, run_sql
from .fakes.ocr_service import SUCCESS_SCENARIOS, load_fixture_json
from .test_jobs import FakeService


def run(coroutine):
    return asyncio.run(coroutine)


class Clock:
    """A settable UTC clock for the document store."""

    def __init__(self):
        self.now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


def upload(client, name="scan.pdf", kind="pdf", **form):
    return follow(client, client.post("/api/ocr/process", files={"document": (name, SAMPLE_BYTES[kind], "application/pdf")}, data=form))


def app_with_clock(**overrides):
    """A test app whose document store uses a settable clock."""
    app = create_app(make_settings(**overrides))
    clock = Clock()
    app.state.store._clock = clock
    return app, clock


@pytest.fixture
def app_clock():
    app, clock = app_with_clock()
    with UserClient(app) as client:
        yield client, clock


@pytest.fixture
def store():
    clock = Clock()
    settings = make_settings()
    database = Database(settings.database_url, schema=settings.database_schema)
    document_store = DocumentStore(database, retention_seconds=24 * 3600, clock=clock)
    document_store.prepare()
    document_store.settings = settings  # for run_sql
    yield document_store, clock
    database.close()


# ── The document store ──────────────────────────────────────────────────────


def test_one_json_document_per_job(store):
    documents, _ = store
    run(documents.create_job(documents.new_job("job-1", owner="alice", file={"name": "a.pdf"})))
    columns = run_sql(
        documents.settings,
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'documents' ORDER BY ordinal_position",
    )
    assert [(c["column_name"], c["data_type"]) for c in columns] == [("id", "text"), ("body", "jsonb")]
    (row,) = run_sql(documents.settings, "SELECT body FROM documents WHERE id = 'job-1'")
    stored = row["body"]  # one nested JSON object, read back as a dict
    # A new job waits in the queue until the dispatcher starts it (services/dispatcher.py).
    assert stored["owner"] == "alice" and stored["status"] == "queued" and stored["corrections"] == {}
    assert stored["queued_at"] == stored["created_at"] and stored["started_at"] is None and stored["attempts"] == 0
    assert parse_time(stored["expires_at"]) - parse_time(stored["created_at"]) == timedelta(hours=24)


def test_jobs_are_scoped_to_their_owner(store):
    documents, _ = store
    run(documents.create_job(documents.new_job("job-1", owner="alice")))
    assert run(documents.get_job("job-1", owner="alice"))["id"] == "job-1"
    assert run(documents.get_job("job-1", owner="bob")) is None
    assert run(documents.delete_job("job-1", owner="bob")) is None
    assert run(documents.get_job("job-1", owner="alice")) is not None


def test_complete_and_fail_only_change_processing_jobs(store):
    documents, _ = store
    run(documents.create_job(documents.new_job("job-1", owner="alice", status="processing")))
    assert run(documents.complete_job("job-1", result={"pages": []}, result_job_id="svc-1")) is True
    # A late poll or a second writer cannot overwrite a finished job.
    assert run(documents.fail_job("job-1", "ocr_job_failed")) is False
    assert run(documents.complete_job("job-1", result={"other": 1}, result_job_id="svc-2")) is False
    job = run(documents.get_job("job-1"))
    assert job["status"] == "done" and job["result"] == {"pages": []} and job["result_job_id"] == "svc-1"
    assert job["completed_at"] is not None
    assert run(documents.find_by_result_job("svc-1", owner="alice"))["id"] == "job-1"
    assert run(documents.find_by_result_job("svc-1", owner="bob")) is None


def test_corrections_need_a_finished_job_of_the_owner(store):
    documents, _ = store
    run(documents.create_job(documents.new_job("job-1", owner="alice", status="processing")))
    assert run(documents.save_corrections("job-1", owner="alice", corrections={"1:0": "x"})) is False
    run(documents.complete_job("job-1", result={}, result_job_id=None))
    assert run(documents.save_corrections("job-1", owner="bob", corrections={"1:0": "x"})) is False
    assert run(documents.save_corrections("job-1", owner="alice", corrections={"1:0": "fixed"})) is True
    assert run(documents.get_job("job-1"))["corrections"] == {"1:0": "fixed"}


def test_expired_jobs_are_hidden_then_taken(store):
    documents, clock = store
    run(documents.create_job(documents.new_job("old", owner="alice", status="done")))
    clock.advance(hours=1)
    run(documents.create_job(documents.new_job("new", owner="alice", status="done")))
    clock.advance(seconds=1)
    run(documents.create_job(documents.new_job("busy", owner="alice", status="processing")))
    clock.advance(hours=23)
    assert run(documents.get_job("old")) is None
    assert [job["id"] for job in run(documents.list_jobs("alice"))] == ["busy", "new"]
    # A job still processing is left for the poller to finish or fail first.
    assert [job["id"] for job in run(documents.take_expired())] == ["old"]
    clock.advance(hours=2)
    assert [job["id"] for job in run(documents.take_expired())] == ["new"]
    assert run(documents.take_expired()) == []


def test_list_leaves_out_results_and_corrections(store):
    documents, _ = store
    run(documents.create_job(documents.new_job("job-1", owner="alice", status="processing")))
    run(documents.complete_job("job-1", result={"big": "x" * 1000}, result_job_id=None))
    (listed,) = run(documents.list_jobs("alice"))
    assert "result" not in listed and "corrections" not in listed and listed["status"] == "done"


def test_values_are_data_not_sql_or_json_paths(store):
    documents, _ = store
    hostile = "x' OR '1'='1"
    run(documents.create_job(documents.new_job("job-1", owner="alice", status="processing")))
    assert run(documents.get_job("job-1", owner=hostile)) is None
    assert run(documents.list_jobs(hostile)) == []
    run(documents.complete_job("job-1", result={"$.owner": "bob", "text": '", "owner": "bob'}, result_job_id=None))
    run(documents.save_corrections("job-1", owner="alice", corrections={"1:0": "'); DROP TABLE documents; --"}))
    job = run(documents.get_job("job-1", owner="alice"))
    assert job["owner"] == "alice" and job["result"]["$.owner"] == "bob"
    assert job["corrections"]["1:0"].startswith("');")


# ── Ownership (signed-in users) ─────────────────────────────────────────────────────────


def test_each_browser_sees_only_its_own_documents():
    app = create_app(make_settings())
    with UserClient(app) as alice, UserClient(app) as bob:
        job = upload(alice).json()
        assert [d["job_id"] for d in alice.get("/api/ocr/jobs").json()] == [job["job_id"]]
        assert bob.get("/api/ocr/jobs").json() == []
        for path in (f"/api/ocr/jobs/{job['job_id']}", f"/api/ocr/jobs/{job['job_id']}/file"):
            assert bob.get(path).status_code == 404
        assert bob.delete(f"/api/ocr/jobs/{job['job_id']}").status_code == 404
        assert bob.put(f"/api/ocr/jobs/{job['job_id']}/corrections", json={"corrections": {}}).status_code == 404
        assert alice.get(f"/api/ocr/jobs/{job['job_id']}").status_code == 200


def test_a_header_cannot_claim_someone_elses_documents():
    app = create_app(make_settings())
    with UserClient(app) as alice, UserClient(app) as mallory:
        upload(alice)
        assert mallory.get("/api/ocr/jobs", headers={"X-User-Id": "anything"}).json() == []


# ── Endpoints ───────────────────────────────────────────────────────────────


def test_results_survive_a_reload(client):
    first = upload(client, name="invoice.pdf", goal="text_only").json()
    again = client.get(f"/api/ocr/jobs/{first['job_id']}")
    assert again.status_code == 200
    body = again.json()
    assert body["result"] == first["result"] and body["goal"] == "text_only"
    assert body["uploaded_file"]["filename"] == "invoice.pdf" and body["expires_at"]
    (listed,) = client.get("/api/ocr/jobs").json()
    assert listed["filename"] == "invoice.pdf" and listed["status"] == "done"
    assert "simulated" not in listed and "source" not in listed


def test_old_rows_with_removed_fields_are_still_read(client):
    """Jobs and batches stored by an older version may still carry ``source``, ``simulated`` and
    ``mock_scenario``: they are ignored, never an error."""
    batch = client.post("/api/ocr/batches", json={"goal": "text_only", "planned_documents": 1}).json()
    job = upload(client, batch_id=batch["batch_id"]).json()
    old = '{"source": "mock", "simulated": true, "mock_scenario": "table", "notice": "x"}'
    run_sql(client.app, "UPDATE documents SET body = body || %s::jsonb", (old,))
    run_sql(client.app, "UPDATE batches SET body = body || %s::jsonb", (old,))
    reread = client.get(f"/api/ocr/jobs/{job['job_id']}")
    assert reread.status_code == 200 and reread.json()["result"] == job["result"]
    (listed,) = client.get("/api/ocr/jobs").json()
    detail = client.get(f"/api/ocr/batches/{batch['batch_id']}").json()
    assert client.get("/api/ocr/batches").status_code == 200
    for body in (reread.json(), listed, detail, detail["items"][0]):
        assert not {"source", "simulated", "mock_scenario", "notice"} & set(body)


def test_new_rows_store_no_removed_fields(client):
    batch = client.post("/api/ocr/batches", json={"goal": "text_only", "planned_documents": 1}).json()
    upload(client, batch_id=batch["batch_id"])
    for table in ("documents", "batches"):
        (row,) = run_sql(client.app, f"SELECT body FROM {table}")
        assert not {"source", "simulated", "mock_scenario"} & set(row["body"]), table


def test_the_original_file_can_be_downloaded(client):
    job = upload(client).json()
    response = client.get(f"/api/ocr/jobs/{job['job_id']}/file")
    assert response.status_code == 200 and response.content == SAMPLE_BYTES["pdf"]
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_corrections_are_saved_and_returned(client):
    job = upload(client).json()
    url = f"/api/ocr/jobs/{job['job_id']}/corrections"
    assert client.put(url, json={"corrections": {"1:0": "Fixed text"}}).status_code == 204
    assert client.get(f"/api/ocr/jobs/{job['job_id']}").json()["corrections"] == {"1:0": "Fixed text"}
    assert client.put(url, json={"corrections": {}}).status_code == 204
    assert client.get(f"/api/ocr/jobs/{job['job_id']}").json()["corrections"] == {}


@pytest.mark.parametrize(
    "corrections",
    [{"title": "x"}, {"1:0; DROP": "x"}, {"1:0": "x" * 20_001}, {"123456:0": "x"}],
)
def test_bad_corrections_are_refused(client, corrections):
    job = upload(client).json()
    response = client.put(f"/api/ocr/jobs/{job['job_id']}/corrections", json={"corrections": corrections})
    assert response.status_code == 422


def test_delete_removes_the_job_and_its_file_at_once(client):
    job = upload(client).json()
    stored = run(client.app.state.store.get_job(job["job_id"]))
    path = client.app.state.file_store.path_of(stored["file"]["stored_as"])
    assert path is not None and path.read_bytes() == SAMPLE_BYTES["pdf"]
    deleted = client.delete(f"/api/ocr/jobs/{job['job_id']}")
    assert deleted.status_code == 200 and deleted.json() == {"status": "deleted", "job_id": job["job_id"]}
    assert not path.exists()
    assert client.get(f"/api/ocr/jobs/{job['job_id']}").status_code == 404
    assert client.get("/api/ocr/jobs").json() == []
    assert client.delete(f"/api/ocr/jobs/{job['job_id']}").status_code == 404
    # Gone from the database too, not just hidden.
    assert run_sql(client.app, "SELECT count(*) AS n FROM documents")[0]["n"] == 0


def test_expired_documents_disappear_from_every_endpoint(app_clock):
    client, clock = app_clock
    job = upload(client).json()
    clock.advance(hours=24, seconds=1)
    assert client.get("/api/ocr/jobs").json() == []
    for path in (f"/api/ocr/jobs/{job['job_id']}", f"/api/ocr/jobs/{job['job_id']}/file"):
        assert client.get(path).status_code == 404


def test_pictures_only_for_the_owner_of_the_result():
    app = create_app(make_settings())
    with UserClient(app) as alice, UserClient(app) as bob:
        job = upload(alice, name="scan-pictures.pdf", goal="accessible").json()
        stored = run(app.state.store.get_job(job["job_id"]))
        result_job = stored["result_job_id"]
        assert result_job == job["result"]["job_id"]
        url = f"/api/ocr/media/{result_job}/picture_1.png"
        assert alice.get(url).status_code == 200
        assert bob.get(url).status_code == 404


# ── The background job poller ───────────────────────────────────────────────


def live_app(fake: FakeService):
    settings = make_settings(ocr_service_url="http://ocr.test:8088", ocr_service_api_key="k")
    app = create_app(settings, ocr_client=LiveOcrClient(settings, transport=httpx.MockTransport(fake.handler)))
    clock = Clock()
    app.state.store._clock = clock
    return app, clock


def poll(app):
    return run(poll_jobs_once(app.state.ocr_client, app.state.store, app.state.settings))


def test_the_poller_stores_a_result_nobody_is_waiting_for():
    fake = FakeService(["running", "done"])
    app, _ = live_app(fake)
    with UserClient(app) as client:
        job = upload(client).json()
        assert poll(app)["waiting"] == 1
        assert poll(app)["done"] == 1
        assert poll(app)["checked"] == 0  # nothing left to poll
        # The browser comes back later: the result is served from the store, not the service.
        requests_before = len(fake.requests)
        done = client.get(f"/api/ocr/jobs/{job['job_id']}")
    assert done.status_code == 200 and done.json()["result"]["pages"]
    assert len(fake.requests) == requests_before


def test_the_poller_records_a_service_failure():
    app, _ = live_app(FakeService(["error"]))
    with UserClient(app) as client:
        job = upload(client).json()
        assert poll(app)["failed"] == 1
        response = client.get(f"/api/ocr/jobs/{job['job_id']}")
    assert response.status_code == 502 and response.json()["error"]["code"] == "ocr_job_failed"


def test_the_poller_gives_up_after_the_service_ttl():
    fake = FakeService([])
    app, clock = live_app(fake)
    with UserClient(app) as client:
        job = upload(client).json()
        clock.advance(seconds=app.state.settings.ocr_service_job_ttl_seconds + 1)
        assert poll(app)["failed"] == 1
        stored = run(app.state.store.get_job(job["job_id"]))
    assert stored["status"] == "failed" and stored["error"]["code"] == "job_expired_at_service"
    assert [r for r in fake.requests if r.method == "GET"] == []


def test_a_request_interrupted_by_a_restart_is_failed(store):
    documents, clock = store
    run(documents.create_job(documents.new_job("job-1", owner="alice", status="processing")))  # no service job id
    settings = make_settings()
    summary = run(poll_jobs_once(None, documents, settings))
    assert summary["waiting"] == 1
    clock.advance(seconds=settings.ocr_request_timeout + 61)
    assert run(poll_jobs_once(None, documents, settings))["failed"] == 1
    assert run(documents.get_job("job-1"))["error"]["code"] == "job_not_submitted"


# ── The retention sweeper ───────────────────────────────────────────────────


def sweeper(app):
    return RetentionSweeper(app.state.store, app.state.file_store, app.state.settings)


def test_the_sweeper_deletes_expired_jobs_and_their_files(app_clock):
    client, clock = app_clock
    old = upload(client).json()
    old_path = client.app.state.file_store.path_of(run(client.app.state.store.get_job(old["job_id"]))["file"]["stored_as"])
    clock.advance(hours=12)
    new = upload(client).json()
    clock.advance(hours=12, seconds=1)
    summary = run(sweeper(client.app).sweep_once())
    assert summary["expired_jobs_deleted"] == 1 and summary["files_unlinked"] == 1
    assert summary["vacuum"] in ("ok", "busy")
    assert not old_path.exists()
    assert [d["job_id"] for d in client.get("/api/ocr/jobs").json()] == [new["job_id"]]


def test_the_sweeper_removes_orphans_and_abandoned_uploads(client):
    files = client.app.state.file_store
    job = upload(client).json()
    kept = files.path_of(run(client.app.state.store.get_job(job["job_id"]))["file"]["stored_as"])
    orphan = files.files / "ab" / "abandoned"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(b"x")
    partial = files.incoming / "upload.part"
    partial.parent.mkdir(parents=True, exist_ok=True)
    partial.write_bytes(b"x")
    fresh_orphan = files.files / "ab" / "just-written"
    fresh_orphan.write_bytes(b"x")

    a_day_ago = time.time() - 25 * 3600
    for path in (orphan, partial, kept):
        os.utime(path, (a_day_ago, a_day_ago))
    summary = run(sweeper(client.app).sweep_once())
    assert summary["orphans_removed"] == 2
    assert not orphan.exists() and not partial.exists()
    # A file still referenced by a job, and a brand-new one (maybe mid-request), are kept.
    assert kept.exists() and fresh_orphan.exists()


def test_test_data_stays_out_of_the_real_data_folder_and_database(client):
    settings = client.app.state.settings
    assert TEST_DATA_DIR in settings.data_dir.parents
    assert settings.database_url == TEST_DATABASE_URL and settings.database_schema.startswith("t_")
    assert client.app.state.store.database.schema == settings.database_schema


# ── Restarts ────────────────────────────────────────────────────────────────


def restarted(app, **overrides):
    """A new app (as after a backend restart) on the same data folder."""
    settings = app.state.settings
    return create_app(make_settings(data_dir=settings.data_dir, **overrides))


def test_jobs_results_and_files_survive_a_restart():
    first = create_app(make_settings())
    with UserClient(first) as browser:
        job = upload(browser, name="invoice-table.pdf", goal="tables").json()
        cookies = dict(browser.cookies)
    with UserClient(restarted(first), cookies=cookies) as browser:
        again = browser.get(f"/api/ocr/jobs/{job['job_id']}")
        assert again.status_code == 200 and again.json()["result"] == job["result"]
        assert browser.get(f"/api/ocr/jobs/{job['job_id']}/file").content == SAMPLE_BYTES["pdf"]
        assert [d["job_id"] for d in browser.get("/api/ocr/jobs").json()] == [job["job_id"]]
    # A browser without the cookie still sees nothing after the restart.
    with UserClient(restarted(first)) as stranger:
        assert stranger.get(f"/api/ocr/jobs/{job['job_id']}").status_code == 404


def test_requests_cut_off_by_a_restart_fail_at_startup():
    first = create_app(make_settings())
    store = first.state.store
    run(store.create_job(store.new_job("sync-job", owner="alice", status="processing")))  # was mid-request
    run(store.create_job(store.new_job("queued-job", owner="alice", status="processing")))
    run(store.set_service_job("queued-job", "svc-1"))  # the OCR service may still finish this one
    with UserClient(restarted(first)) as client:
        jobs = {job_id: run(client.app.state.store.get_job(job_id)) for job_id in ("sync-job", "queued-job")}
    assert jobs["sync-job"]["status"] == "failed" and jobs["sync-job"]["error"]["code"] == "job_not_submitted"
    assert jobs["queued-job"]["status"] == "processing"


def test_the_sweeper_runs_once_at_startup():
    first = create_app(make_settings())
    with UserClient(first) as client:
        job = upload(client).json()
    store = first.state.store
    stored = run(store.get_job(job["job_id"]))
    path = first.state.file_store.path_of(stored["file"]["stored_as"])
    # make it expire while the backend is "off"
    run_sql(first, "UPDATE documents SET body = body || '{\"expires_at\": \"2000-01-01T00:00:00.000000Z\"}'")
    with UserClient(restarted(first, sweeper_enabled=True, sweeper_interval_seconds=3600)) as client:
        for _ in range(100):
            if not path.exists():
                break
            time.sleep(0.02)
        rows = run_sql(first, "SELECT count(*) AS n FROM documents")[0]["n"]
    assert rows == 0 and not path.exists()


# ── Deleting while a document is processed ──────────────────────────────────


def test_a_document_deleted_while_processing_stays_deleted(fake_ocr):
    settings = make_settings()

    class DeletedMidway(LiveOcrClient):
        async def process(self, *args, **kwargs):
            (job,) = await self.store.processing_jobs()
            assert await self.store.delete_job(job["id"], owner=job["owner"]) is not None
            return await super().process(*args, **kwargs)

    ocr = DeletedMidway(settings, transport=httpx.ASGITransport(app=fake_ocr.app))
    app = create_app(settings, ocr_client=ocr)
    ocr.store = app.state.store
    with UserClient(app) as client:
        response = upload(client)
        # The result that arrives afterwards is not stored: the document stays deleted.
        assert response.status_code == 404 and response.json()["error"]["code"] == "job_not_found"
        assert client.get("/api/ocr/jobs").json() == []
        assert run_sql(app, "SELECT count(*) AS n FROM documents")[0]["n"] == 0


# ── The OCR result is stored as one nested object, unchanged ────────────────


@pytest.mark.parametrize("scenario", SUCCESS_SCENARIOS)
def test_every_result_shape_round_trips_unchanged(scenario, fake_ocr):
    clock = MonotonicClock()
    fake_ocr.clock, fake_ocr.job_seconds = clock, 1
    app = create_app(make_settings())
    with UserClient(app) as client:
        first = upload(client, name=f"doc-{scenario}.pdf")
        job_id = first.json()["job_id"]
        clock.now += 10  # long documents: let the service's job finish
        result = client.get(f"/api/ocr/jobs/{job_id}").json()["result"]
        (row,) = run_sql(app, "SELECT body FROM documents WHERE id = %s", (job_id,))
    expected = load_fixture_json(scenario)
    stored = row["body"]["result"]
    # Stored as one nested document (pages -> elements -> bbox, tables, formulas, pictures, warnings),
    # read back exactly as the OCR service returned it.
    assert stored == result == fake_ocr.expected_result(row["body"]["result_job_id"])
    assert result["page_count"] == expected["page_count"] and len(result["pages"]) == len(expected["pages"])
    for got, want in zip(result["pages"], expected["pages"]):
        assert [e["type"] for e in got["elements"]] == [e["type"] for e in want["elements"]]
        assert [e.get("bbox") for e in got["elements"]] == [e.get("bbox") for e in want["elements"]]
        assert [e.get("text") for e in got["elements"]] == [e.get("text") for e in want["elements"]]


class MonotonicClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# ── Paths that try to leave the storage folder ──────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        "/api/ocr/jobs/..%2F..%2Fplatform.db/file",
        "/api/ocr/jobs/{job}%2F..%2F..%2Fplatform.db",
        "/api/ocr/jobs/..%252F..%252Fplatform.db",
        "/api/ocr/media/{job}/..%2F..%2Fplatform.db",
        "/api/ocr/media/..%2F/picture_1.png",
        "/api/data/platform.db",
        "/api/files",
    ],
)
def test_paths_cannot_leave_the_storage_folder(client, path):
    job = upload(client).json()
    response = client.get(path.format(job=job["job_id"]))
    assert response.status_code in (404, 405, 422)
    assert b"SQLite format" not in response.content and SAMPLE_BYTES["pdf"] not in response.content


def test_a_result_with_a_nul_character_is_still_stored(store):
    """PostgreSQL's JSONB cannot hold U+0000; OCR text could (rarely) contain one. It is dropped."""
    documents, _ = store
    run(documents.create_job(documents.new_job("job-nul", owner="alice", status="processing")))
    result = {"pages": [{"elements": [{"text": "INVOICE\x00 2291", "bbox": {"xmin": 0.1}}]}]}
    assert run(documents.complete_job("job-nul", result=result, result_job_id="r1")) is True
    stored = run(documents.get_job("job-nul"))["result"]
    assert stored == {"pages": [{"elements": [{"text": "INVOICE 2291", "bbox": {"xmin": 0.1}}]}]}
