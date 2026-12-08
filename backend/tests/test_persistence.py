"""The persistence layer: repository behaviour, the retention sweeper, streaming uploads,
the delete endpoint and startup reconciliation. See docs/DATABASE.md for the design."""

from __future__ import annotations

import asyncio
import hashlib
import httpx
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app.db.database import Database, run_migrations
from app.db.repository import FileDraft, NewJob, UserRepository, utcnow
from app.main import create_app
from app.services.live_ocr import LiveOcrClient
from app.services.mock_ocr import MockOcrClient
from app.services.retention import RetentionSweeper
from app.storage.files import FileStore

from .conftest import SAMPLE_BYTES, make_settings
from .test_jobs import FakeService


def run(coro):
    return asyncio.run(coro)


@dataclass
class Clock:
    """A fake clock the repository and tests share, so expiry can be simulated."""

    epoch: float = 0.0

    def __call__(self) -> datetime:
        return datetime(2026, 1, 1) + timedelta(seconds=self.epoch)

    def advance(self, seconds: float) -> None:
        self.epoch += seconds


def make_repository(tmp_path, clock: Clock, *, retention_seconds: float = 3600.0):
    database = Database(
        make_settings(data_dir=tmp_path, database_url=f"sqlite+aiosqlite:///{tmp_path}/repo.db")
    )
    run_migrations(database.url)
    repository = UserRepository(
        database.session_factory, retention_seconds=retention_seconds, clock=clock
    )
    run(repository.ensure_user("alice"))
    run(repository.ensure_user("bob"))
    return database, repository


def new_job(user_id, job_id="job-1", **overrides) -> NewJob:
    values = dict(
        id=job_id,
        user_id=user_id,
        source="mock",
        simulated=True,
        goal="text_only",
        options_json='{"describe_pictures": false, "include_crops": false}',
        expert_overrides_used=False,
        mock_scenario=None,
        original_filename="scan.png",
        content_type="image/png",
        detected_format="png",
        size_bytes=len(SAMPLE_BYTES["png"]),
        file=FileDraft(
            id=uuid.uuid4(),
            kind="upload",
            sha256="0" * 64,
            size_bytes=len(SAMPLE_BYTES["png"]),
            storage_path="files/aa/upload-1",
        ),
    )
    values.update(overrides)
    return NewJob(**values)


# ── Repository: ownership, expiry, soft delete ──────────────────────────────


def test_job_round_trip_keeps_owner_and_payload(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    run(repository.create_job(new_job(user.id)))

    stored = run(repository.get_job("job-1", owner_id=user.id))
    assert stored is not None
    assert stored.status == "processing" and stored.goal == "text_only"
    assert stored.original_filename == "scan.png" and stored.size_bytes == len(SAMPLE_BYTES["png"])
    assert stored.expires_at > clock()

    # Another user must not see it, even when they know the job id.
    bob = run(repository.ensure_user("bob"))
    assert run(repository.get_job("job-1", owner_id=bob.id)) is None
    # Without an owner filter it is still there (the sweeper works this way).
    assert run(repository.get_job("job-1")).user_id == user.id
    run(database.dispose())


def test_expired_jobs_are_hidden_but_processing_waits(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock, retention_seconds=60)
    user = run(repository.ensure_user("alice"))
    run(repository.create_job(new_job(user.id, "finished", file=None)))
    run(repository.complete_job("finished", result_json='{"job_id": "finished"}'))
    run(repository.create_job(new_job(user.id, "still-going", file=None)))

    clock.advance(59)
    assert run(repository.get_job("finished")) is not None
    clock.advance(2)
    # Lazy retention: the expired one is invisible, the processing one is not dropped.
    assert run(repository.get_job("finished")) is None
    assert run(repository.get_job("still-going")) is not None
    run(database.dispose())


def test_soft_delete_hides_the_job_immediately(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    run(repository.create_job(new_job(user.id, file=None)))

    assert run(repository.soft_delete_job("job-1", user.id)) is True
    assert run(repository.get_job("job-1")) is None
    # A second delete is a no-op (already gone), not a new delete time.
    assert run(repository.soft_delete_job("job-1", user.id)) is False
    run(database.dispose())


def test_soft_delete_is_owner_only(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    bob = run(repository.ensure_user("bob"))
    run(repository.create_job(new_job(user.id, file=None)))

    assert run(repository.soft_delete_job("job-1", bob.id)) is False
    assert run(repository.get_job("job-1", owner_id=user.id)) is not None
    run(database.dispose())


def test_purge_waits_for_the_grace_window(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    run(repository.create_job(new_job(user.id, file=None)))
    run(repository.soft_delete_job("job-1", user.id))

    # Within the 1h grace the deleted job is not purgeable yet...
    assert run(repository.find_purgeable(now=clock(), grace_seconds=3600)) == []
    clock.advance(3601)
    # ...after it, the sweeper sees it with its files.
    candidates = run(repository.find_purgeable(now=clock(), grace_seconds=3600))
    assert [c.job_id for c in candidates] == ["job-1"]
    assert candidates[0].file_paths == ["files/aa/upload-1"]
    assert run(repository.delete_jobs([c.job_id for c in candidates])) == 1
    run(database.dispose())


# ── The retention sweeper ───────────────────────────────────────────────────


def _write(store: FileStore, content: bytes) -> str:
    temp = store.new_temp_path()
    temp.write_bytes(content)
    return store.keep(temp, uuid.uuid4().hex)


def test_sweeper_purges_expired_jobs_and_unlinks_files(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock, retention_seconds=60)
    store = FileStore(tmp_path / "data")
    store.prepare()
    user = run(repository.ensure_user("alice"))
    draft = FileDraft(
        id=uuid.uuid4(),
        kind="upload",
        sha256="0" * 64,
        size_bytes=10,
        storage_path=_write(store, b"expired-bytes"),
    )
    run(repository.create_job(new_job(user.id, file=draft)))
    run(repository.create_job(new_job(user.id, "keeper", file=None)))

    sweeper = RetentionSweeper(
        repository, store, database, make_settings(data_dir=tmp_path, delete_grace_minutes=0)
    )
    clock.advance(120)
    summary = run(sweeper.sweep_once())

    assert summary["expired_jobs_deleted"] == 1
    assert summary["files_unlinked"] == 1
    assert not store.exists(draft.storage_path), "the stored file must be unlinked with its job"
    assert run(repository.get_job("keeper")) is not None
    run(database.dispose())


def test_sweeper_fails_processing_jobs_older_than_the_service_ttl(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    run(repository.create_job(new_job(user.id, file=None)))
    sweeper = RetentionSweeper(
        repository, FileStore(tmp_path), database, make_settings(ocr_service_job_ttl_seconds=60)
    )
    clock.advance(61)
    summary = run(sweeper.sweep_once())
    assert summary["stale_jobs_failed"] == 1
    stored = run(repository.get_job("job-1"))
    assert stored.status == "failed" and stored.error_code == "job_expired_at_service"
    run(database.dispose())


def test_sweep_logs_counts_but_never_content(tmp_path, caplog):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    run(repository.create_job(new_job(user.id, file=None)))
    sweeper = RetentionSweeper(
        repository, FileStore(tmp_path), database, make_settings(delete_grace_minutes=0)
    )
    with caplog.at_level("INFO"):
        run(sweeper.sweep_once())
    assert any("retention sweep" in record.getMessage() for record in caplog.records)
    for record in caplog.records:
        blob = record.getMessage() + str(record.__dict__)
        assert "scan.png" not in blob and "job-1" not in blob
    run(database.dispose())


# ── Streaming uploads and the delete endpoint (HTTP level) ──────────────────


def _upload(filename: str):
    return {"document": (filename, SAMPLE_BYTES["png"], "image/png")}


def test_streaming_upload_is_stored_on_disk_not_in_the_row(client):
    body = client.post("/api/ocr/process", files=_upload("scan.png"), data={"goal": "text_only"})
    assert body.status_code == 200
    job_id = body.json()["job_id"]

    app = client.app
    stored_files = run(app.state.repository.files_for_job(job_id))
    assert len(stored_files) == 1
    record = stored_files[0]
    assert record.size_bytes == len(SAMPLE_BYTES["png"])
    assert record.sha256 == hashlib.sha256(SAMPLE_BYTES["png"]).hexdigest()
    # DATA_DIR/files/<2-hex-prefix>/<uuid>, and the file is really there.
    prefix, name = record.storage_path.split("/")
    assert prefix == name[:2] and len(name) == 32
    on_disk = app.state.file_store.root / record.storage_path
    assert on_disk.is_file() and on_disk.read_bytes() == SAMPLE_BYTES["png"]
    assert record.kind == "upload"


def test_delete_hides_job_and_media_for_its_owner(client):
    body = client.post("/api/ocr/process", files=_upload("scan.png"), data={"goal": "text_only"}).json()
    job_id = body["job_id"]

    deleted = client.delete(f"/api/ocr/jobs/{job_id}")
    assert deleted.status_code == 200 and deleted.json() == {"status": "deleted", "job_id": job_id}
    # The job and its result are gone from every query...
    assert client.get(f"/api/ocr/jobs/{job_id}").status_code == 404
    # ...including the picture proxy (the result carried picture crops).
    assert client.get("/api/ocr/media/mock-pictures-0001/picture_0.png").status_code == 404


def test_delete_is_owner_only(client):
    body = client.post(
        "/api/ocr/process",
        files=_upload("scan.png"),
        data={"goal": "text_only"},
        headers={"X-User-Id": "alice"},
    ).json()

    # Bob cannot delete Alice's document, and cannot even tell that it exists.
    assert client.delete(f"/api/ocr/jobs/{body['job_id']}", headers={"X-User-Id": "bob"}).status_code == 404
    assert client.get(f"/api/ocr/jobs/{body['job_id']}", headers={"X-User-Id": "bob"}).status_code == 404
    # Alice still sees her job...
    assert client.get(f"/api/ocr/jobs/{body['job_id']}", headers={"X-User-Id": "alice"}).status_code == 200
    # ...and can delete it.
    assert client.delete(f"/api/ocr/jobs/{body['job_id']}", headers={"X-User-Id": "alice"}).status_code == 200


def test_delete_of_an_unknown_job_is_a_404(client):
    assert client.delete("/api/ocr/jobs/never-started").status_code == 404
    # A malformed id never reaches the repository either.
    assert client.delete("/api/ocr/jobs/" + "x" * 101).status_code == 422


# ── Startup reconciliation ──────────────────────────────────────────────────


def test_startup_marks_stale_processing_jobs_failed(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    run(repository.create_job(new_job(user.id, "svc-job-1", service_job_id="svc-job-1", file=None)))
    clock.advance(3601)  # the OCR service drops jobs after ~1h

    settings = make_settings(data_dir=tmp_path, ocr_service_job_ttl_seconds=3600)
    with TestClient(create_app(settings, ocr_client=MockOcrClient(settings))) as client:
        stored = run(client.app.state.repository.get_job("svc-job-1", owner_id=user.id))
        assert stored.status == "failed"
        assert stored.error_code == "job_expired_at_service"
    run(database.dispose())


def test_startup_re_fetches_a_result_that_arrived_while_down(tmp_path):
    clock = Clock()
    database, repository = make_repository(tmp_path, clock)
    user = run(repository.ensure_user("alice"))
    # The restart happened seconds after the job was accepted (not a stale one).
    run(
        repository.create_job(
            new_job(user.id, "svc-job-1", service_job_id="svc-job-1", file=None, created_at=utcnow())
        )
    )

    # The service had already finished the job before the restart; reconciliation must
    # fetch and store the result right away, without the browser polling first.
    fake = FakeService(["done"])
    settings = make_settings(
        data_dir=tmp_path,
        ocr_mock_mode=False,
        ocr_service_url="http://ocr.test:8088",
        ocr_service_api_key="k",
        ocr_service_job_ttl_seconds=3600,
    )
    client = LiveOcrClient(settings, transport=httpx.MockTransport(fake.handler))
    with TestClient(create_app(settings, ocr_client=client)) as test_client:
        stored = run(test_client.app.state.repository.get_job("svc-job-1", owner_id=user.id))
        assert stored.status == "done" and stored.result_json is not None
        response = test_client.get("/api/ocr/jobs/svc-job-1", headers={"X-User-Id": "alice"})
        assert response.status_code == 200 and response.json()["status"] == "completed"
    run(database.dispose())
