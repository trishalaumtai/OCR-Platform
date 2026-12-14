"""Background ZIP exports (POST/GET/DELETE /api/ocr/exports...): the worker, progress, the ZIP's
contents, limits, ownership, retention (deletion, expiry, orphan files) and restart recovery."""

from __future__ import annotations

import asyncio
import io
import json
import time
import zipfile
from datetime import timedelta

import pytest

from app.main import create_app
from app.services import exports as exporters
from app.services.export_support import UniqueNames, safe_name
from app.services.retention import RetentionSweeper
from app.storage.documents import format_time, utcnow

from .conftest import SAMPLE_BYTES, UserClient, follow, make_settings, run_sql

ROOT = "OCR_Batch_Results"


def upload(client, name="scan-table.pdf", goal="editable_copy", **form):
    kind = name.rsplit(".", 1)[-1].lower()
    data = SAMPLE_BYTES["pdf" if kind == "pdf" else "png"]
    return follow(client, client.post(
        "/api/ocr/process", files={"document": (name, data, "application/octet-stream")}, data={"goal": goal, **form}
    ))


def done(client, name="scan-table.pdf", **form) -> str:
    response = upload(client, name, **form)
    assert response.status_code == 200, response.text
    return response.json()["job_id"]


def start(client, fmt="docx", **body):
    return client.post("/api/ocr/exports", json={"format": fmt, **body})


def wait(client, export_id, timeout=15.0) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        body = client.get(f"/api/ocr/exports/{export_id}").json()
        if body["status"] in ("done", "failed"):
            return body
        if time.monotonic() > deadline:
            raise AssertionError(f"export still {body['status']}")
        time.sleep(0.02)


def finished_zip(client, fmt="docx", **body) -> tuple[dict, zipfile.ZipFile]:
    response = start(client, fmt, **body)
    assert response.status_code == 202, response.text
    job = wait(client, response.json()["export_id"])
    assert job["status"] == "done", job
    download = client.get(job["download_url"])
    assert download.status_code == 200
    return job, zipfile.ZipFile(io.BytesIO(download.content))


def summary_of(archive: zipfile.ZipFile) -> dict:
    return json.loads(archive.read(f"{ROOT}/batch_summary.json"))


def error_of(response):
    return response.status_code, response.json()["error"]["code"]


@pytest.fixture
def idle():
    """A signed-in client whose app does not build exports (they stay queued)."""
    with UserClient(create_app(make_settings(export_worker_enabled=False))) as client:
        yield client


# ── building ZIPs ─────────────────────────────────────────────────────────────


def test_zip_of_selected_documents(client):
    first, second = done(client, "invoice-table.pdf"), done(client, "letter.pdf")
    job, archive = finished_zip(client, "docx", job_ids=[first, second])
    assert (job["total"], job["completed"], job["failed"], job["skipped"]) == (2, 2, 0, 0)
    assert job["batch_id"] is None and job["error_code"] is None
    assert job["download_url"] == f"/api/ocr/exports/{job['export_id']}/download"
    names = archive.namelist()
    assert sorted(names) == sorted([f"{ROOT}/invoice-table.docx", f"{ROOT}/letter.docx", f"{ROOT}/batch_summary.json"])
    assert archive.testzip() is None
    import docx

    document = docx.Document(io.BytesIO(archive.read(f"{ROOT}/invoice-table.docx")))
    assert document.tables
    summary = summary_of(archive)
    assert summary == {
        "export_id": job["export_id"], "batch_id": None, "format": "docx", "submitted": 2, "exported": 2,
        "failed": 0, "skipped": 0,
        "items": [
            {"job_id": first, "file": "invoice-table.docx", "status": "exported", "reason": None},
            {"job_id": second, "file": "letter.docx", "status": "exported", "reason": None},
        ],
    }


def test_download_headers(client):
    job, _ = finished_zip(client, "txt", job_ids=[done(client, "a.pdf")])
    response = client.get(job["download_url"])
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert "filename*=UTF-8''OCR_Batch_Results.zip" in response.headers["content-disposition"]


def test_zip_of_a_batch_skips_what_cannot_be_exported(client):
    batch = client.post("/api/ocr/batches", json={"goal": "tables", "planned_documents": 2}).json()["batch_id"]
    with_table = done(client, "sheet-table.pdf", batch_id=batch)
    without = done(client, "notes.pdf", batch_id=batch)
    job, archive = finished_zip(client, "xlsx", batch_id=batch)
    assert job["batch_id"] == batch
    assert (job["total"], job["completed"], job["failed"], job["skipped"]) == (2, 1, 0, 1)
    assert f"{ROOT}/sheet-table.xlsx" in archive.namelist()
    items = {item["job_id"]: item for item in summary_of(archive)["items"]}
    assert items[with_table]["status"] == "exported"
    assert items[without] == {"job_id": without, "file": None, "status": "skipped", "reason": "export_unavailable:no_tables"}
    # Listing by batch finds it.
    assert [e["export_id"] for e in client.get("/api/ocr/exports", params={"batch_id": batch}).json()] == [job["export_id"]]
    assert client.get("/api/ocr/exports", params={"batch_id": "other"}).json() == []


def test_unfinished_documents_are_skipped(client):
    finished = done(client, "a.pdf")
    running = upload(client, "long_document.pdf").json()["job_id"]  # still at the (fake) service
    job, archive = finished_zip(client, "txt", job_ids=[running, finished])
    assert (job["completed"], job["skipped"]) == (1, 1)
    assert summary_of(archive)["items"][0] == {"job_id": running, "file": None, "status": "skipped", "reason": "not_done"}


def test_one_failing_document_does_not_stop_the_others(client, monkeypatch):
    real = exporters.write_export
    bad = done(client, "bad.pdf")
    good = done(client, "good.pdf")

    def flaky(source, fmt, out, **kwargs):
        if source.job["id"] == bad:
            raise RuntimeError("boom")
        return real(source, fmt, out, **kwargs)

    monkeypatch.setattr(exporters, "write_export", flaky)
    job, archive = finished_zip(client, "md", job_ids=[bad, good])
    assert (job["completed"], job["failed"], job["skipped"]) == (1, 1, 0)
    assert summary_of(archive)["items"][0] == {"job_id": bad, "file": None, "status": "failed", "reason": "export_failed"}
    assert f"{ROOT}/good.md" in archive.namelist()
    assert list(client.app.state.export_files.tmp.iterdir()) == []  # scratch files cleaned up


def test_csv_has_one_file_per_table(client):
    job_id = done(client, "sheet-table.pdf")
    _, archive = finished_zip(client, "csv", job_ids=[job_id])
    assert f"{ROOT}/sheet-table-table-1.csv" in archive.namelist()
    assert "Notebook" in archive.read(f"{ROOT}/sheet-table-table-1.csv").decode("utf-8-sig")
    assert summary_of(archive)["items"][0]["file"] == "sheet-table-table-1.csv"


def test_images_are_unpacked_into_a_folder(client, fake_ocr):
    job_id = done(client, "scan-pictures.png", goal="editable_copy")
    _, archive = finished_zip(client, "images", job_ids=[job_id])
    inside = [n for n in archive.namelist() if n.startswith(f"{ROOT}/scan-pictures-images/")]
    assert any(n.endswith(".png") for n in inside)
    assert summary_of(archive)["items"][0]["file"] == "scan-pictures-images/"
    assert fake_ocr.media_requests


def test_latex_in_a_zip(client):
    job_id = done(client, "sheet-table.pdf")
    _, archive = finished_zip(client, "tex", job_ids=[job_id])
    name = "sheet-table.tex"
    assert summary_of(archive)["items"][0] == {"job_id": job_id, "file": name, "status": "exported", "reason": None}
    data = archive.read(f"{ROOT}/{name}").decode("utf-8")
    assert data.rstrip().endswith("\\end{document}")


def test_the_knowledge_base_format_is_gone(client):
    job_id = done(client, "sheet-table.pdf")
    response = client.get(f"/api/ocr/jobs/{job_id}/export", params={"format": "jsonl"})
    assert response.status_code == 422


def test_duplicate_names_get_a_number(client):
    ids = [done(client, "report.pdf"), done(client, "report.pdf"), done(client, "REPORT.pdf")]
    _, archive = finished_zip(client, "txt", job_ids=ids)
    files = [item["file"] for item in summary_of(archive)["items"]]
    assert files == ["report.txt", "report (2).txt", "REPORT (3).txt"]
    assert len(set(archive.namelist())) == 4


@pytest.mark.parametrize(
    "raw, expected",
    [("../../etc/passwd", "____etc_passwd"), ("a/b\\c", "a_b_c"), ("..", "_"),
     ("con", "_con"), ("x\x00y\x1fz", "x_y_z"), ("", "document"), ("  .hidden. ", "hidden"), ('a:b*c?"d', "a_b_c__d")],
)
def test_safe_names(raw, expected):
    name = safe_name(raw)
    assert name == expected
    assert "/" not in name and "\\" not in name and ".." not in name


def test_unique_names():
    names = UniqueNames()
    assert [names.take("a"), names.take("A"), names.take("a"), names.take("a", ".png"), names.take("a", ".png")] == [
        "a", "A (2)", "a (3)", "a", "a (2)"
    ]


def test_progress_is_stored_after_every_document(idle):
    ids = [done(idle, f"doc{n}.pdf") for n in range(3)]
    export_id = start(idle, "txt", job_ids=ids).json()["export_id"]
    store, worker = idle.app.state.store, idle.app.state.export_worker
    seen: list[dict] = []
    real = store.update_running_export

    async def spy(export_id, changes):
        seen.append(dict(changes))
        return await real(export_id, changes)

    store.update_running_export = spy

    async def build():
        export = await store.claim_next_export()
        assert export["id"] == export_id
        return await worker.build(export)

    assert asyncio.run(build()) == "done"
    progress = [s for s in seen if "status" not in s]
    assert progress == [
        {"completed": 1, "failed": 0, "skipped": 0},
        {"completed": 2, "failed": 0, "skipped": 0},
        {"completed": 3, "failed": 0, "skipped": 0},
    ]
    assert idle.get(f"/api/ocr/exports/{export_id}").json()["status"] == "done"


# ── requests, limits, ownership ───────────────────────────────────────────────


def test_download_before_done_is_409(idle):
    export = start(idle, "txt", job_ids=[done(idle, "a.pdf")]).json()
    assert export["status"] == "queued" and export["download_url"] is None
    assert (export["total"], export["completed"]) == (1, 0)
    assert error_of(idle.get(f"/api/ocr/exports/{export['export_id']}/download")) == (409, "export_not_ready")


def test_list_get_delete(idle):
    job_id = done(idle, "a.pdf")
    first = start(idle, "txt", job_ids=[job_id]).json()
    second = start(idle, "md", job_ids=[job_id]).json()
    listed = idle.get("/api/ocr/exports").json()
    assert [e["export_id"] for e in listed] == [second["export_id"], first["export_id"]]
    assert idle.get(f"/api/ocr/exports/{first['export_id']}").json() == first
    response = idle.delete(f"/api/ocr/exports/{first['export_id']}")
    assert response.status_code == 200 and response.json() == {"status": "deleted", "export_id": first["export_id"]}
    assert error_of(idle.get(f"/api/ocr/exports/{first['export_id']}")) == (404, "export_not_found")
    assert error_of(idle.delete(f"/api/ocr/exports/{first['export_id']}")) == (404, "export_not_found")
    assert [e["export_id"] for e in idle.get("/api/ocr/exports").json()] == [second["export_id"]]


def test_deleting_an_export_removes_its_file(client):
    job, _ = finished_zip(client, "txt", job_ids=[done(client, "a.pdf")])
    path = client.app.state.export_files.zip_path(job["export_id"])
    assert path.is_file()
    assert client.delete(f"/api/ocr/exports/{job['export_id']}").status_code == 200
    assert not path.exists()


def test_other_users_exports_are_404(client):
    job_id = done(client, "a.pdf")
    job, _ = finished_zip(client, "txt", job_ids=[job_id])
    export_id = job["export_id"]
    with UserClient(client.app) as stranger:
        assert error_of(stranger.get(f"/api/ocr/exports/{export_id}")) == (404, "export_not_found")
        assert error_of(stranger.get(f"/api/ocr/exports/{export_id}/download")) == (404, "export_not_found")
        assert error_of(stranger.delete(f"/api/ocr/exports/{export_id}")) == (404, "export_not_found")
        assert stranger.get("/api/ocr/exports").json() == []
        # Nor can a stranger put someone else's documents (or batch) into their own export.
        assert error_of(start(stranger, "txt", job_ids=[job_id])) == (404, "job_not_found")
        batch = client.post("/api/ocr/batches", json={"goal": "text_only", "planned_documents": 1}).json()["batch_id"]
        assert error_of(start(stranger, "txt", batch_id=batch)) == (404, "batch_not_found")
    assert client.get(f"/api/ocr/exports/{export_id}").status_code == 200


def test_active_export_limit():
    with UserClient(create_app(make_settings(export_worker_enabled=False, export_max_active_per_user=2))) as client:
        job_id = done(client, "a.pdf")
        assert start(client, "txt", job_ids=[job_id]).status_code == 202
        assert start(client, "txt", job_ids=[job_id]).status_code == 202
        response = start(client, "txt", job_ids=[job_id])
        assert error_of(response) == (429, "export_limit")
        assert response.json()["error"]["details"]["limit"] == 2 and "retry-after" in response.headers
        with UserClient(client.app) as other:  # per user
            assert start(other, "txt", job_ids=[done(other, "b.pdf")]).status_code == 202


def test_document_limit_and_bad_requests():
    with UserClient(create_app(make_settings(export_worker_enabled=False, export_max_documents=1))) as client:
        a, b = done(client, "a.pdf"), done(client, "b.pdf")
        response = start(client, "txt", job_ids=[a, b])
        assert error_of(response) == (422, "export_too_many_documents")
        assert start(client, "txt", job_ids=[a, a]).status_code == 202  # the same document counts once
        assert error_of(start(client, "exe", job_ids=[a])) == (422, "invalid_export_format")
        assert error_of(start(client, "txt")) == (422, "invalid_request")
        assert error_of(start(client, "txt", job_ids=[a], batch_id="x")) == (422, "invalid_request")
        assert error_of(start(client, "txt", job_ids=[])) == (422, "export_empty")
        assert error_of(start(client, "txt", job_ids=["../etc"])) == (422, "invalid_request")
        assert error_of(start(client, "txt", job_ids=["unknown"])) == (404, "job_not_found")


# ── retention ─────────────────────────────────────────────────────────────────


def test_export_expires_with_its_earliest_document(idle):
    a, b = done(idle, "a.pdf"), done(idle, "b.pdf")
    earlier = format_time(utcnow() + timedelta(hours=1))
    run_sql(idle.app, "UPDATE documents SET body = jsonb_set(body, '{expires_at}', to_jsonb(%s::text)) WHERE id = %s",
            (earlier, b))
    assert start(idle, "txt", job_ids=[a, b]).json()["expires_at"] == earlier


def test_deleting_a_document_deletes_exports_containing_it(client):
    a, b = done(client, "a.pdf"), done(client, "b.pdf")
    with_a, _ = finished_zip(client, "txt", job_ids=[a, b])
    only_b, _ = finished_zip(client, "txt", job_ids=[b])
    path = client.app.state.export_files.zip_path(with_a["export_id"])
    assert path.is_file()
    assert client.delete(f"/api/ocr/jobs/{a}").status_code == 200
    assert client.get(f"/api/ocr/exports/{with_a['export_id']}").status_code == 404
    assert not path.exists()
    assert client.get(f"/api/ocr/exports/{only_b['export_id']}").json()["status"] == "done"


def test_deleting_a_batch_deletes_its_exports(client):
    batch = client.post("/api/ocr/batches", json={"goal": "text_only", "planned_documents": 1}).json()["batch_id"]
    done(client, "a.pdf", batch_id=batch)
    job, _ = finished_zip(client, "txt", batch_id=batch)
    assert client.delete(f"/api/ocr/batches/{batch}").status_code == 200
    assert client.get(f"/api/ocr/exports/{job['export_id']}").status_code == 404
    assert not client.app.state.export_files.zip_path(job["export_id"]).exists()


def sweeper_for(app) -> RetentionSweeper:
    state = app.state
    return RetentionSweeper(state.store, state.file_store, state.settings, state.accounts, state.export_files)


def test_sweeper_deletes_expired_exports_and_orphan_files(client):
    job, _ = finished_zip(client, "txt", job_ids=[done(client, "a.pdf")])
    kept, _ = finished_zip(client, "md", job_ids=[done(client, "b.pdf")])
    files = client.app.state.export_files
    run_sql(client.app, "UPDATE exports SET body = jsonb_set(body, '{expires_at}', to_jsonb(%s::text)) WHERE id = %s",
            ("2000-01-01T00:00:00.000000Z", job["export_id"]))
    orphan_zip = files.root / "0123abcd.zip"
    stale_part = files.root / "4567ef.zip.part"
    scratch = files.tmp / "left-over.tmp"
    stray = files.root / "unexpected.bin"
    for path in (orphan_zip, stale_part, scratch, stray):
        path.write_bytes(b"x")
    summary = asyncio.run(sweeper_for(client.app).sweep_once(wall_clock=time.time() + 2 * 3600))
    assert summary["expired_exports_deleted"] == 1
    assert summary["export_files_removed"] == 5  # the expired ZIP and the four strays
    assert not files.zip_path(job["export_id"]).exists()
    assert not any(p.exists() for p in (orphan_zip, stale_part, scratch, stray))
    assert files.zip_path(kept["export_id"]).is_file()  # a live export keeps its file
    assert client.get(f"/api/ocr/exports/{kept['export_id']}").json()["status"] == "done"


def test_sweeper_leaves_recent_files_alone(client):
    files = client.app.state.export_files
    fresh = files.root / "89abcd.zip.part"
    fresh.write_bytes(b"x")
    asyncio.run(sweeper_for(client.app).sweep_once())
    assert fresh.exists()


def test_running_exports_are_requeued_at_startup():
    settings = make_settings(export_worker_enabled=False)
    with UserClient(create_app(settings)) as client:
        export_id = start(client, "txt", job_ids=[done(client, "a.pdf")]).json()["export_id"]
        cookies = dict(client.cookies)
    run_sql(settings, "UPDATE exports SET body = body || '{\"status\": \"running\", \"completed\": 1}'::jsonb WHERE id = %s",
            (export_id,))
    files_root = settings.data_dir / "exports"
    part = files_root / f"{export_id}.zip.part"
    part.write_bytes(b"half a zip")
    (files_root / "tmp" / "scratch.tmp").write_bytes(b"x")
    # Restart, still without the worker: the export is queued again and the partial file is gone.
    with UserClient(create_app(settings), cookies=cookies) as client:
        body = client.get(f"/api/ocr/exports/{export_id}").json()
        assert (body["status"], body["completed"]) == ("queued", 0)
        assert not part.exists() and list((files_root / "tmp").iterdir()) == []
    # Restart with the worker: it is built.
    with UserClient(create_app(make_settings(data_dir=settings.data_dir)), cookies=cookies) as client:
        assert wait(client, export_id)["status"] == "done"


def test_a_document_cannot_shadow_the_summary(client):
    _, archive = finished_zip(client, "json", job_ids=[done(client, "batch_summary.pdf")])
    assert summary_of(archive)["items"][0]["file"] == "batch_summary (2).json"


def test_selected_documents_of_one_batch_belong_to_it(idle):
    batch = idle.post("/api/ocr/batches", json={"goal": "text_only", "planned_documents": 2}).json()["batch_id"]
    a, b = done(idle, "a.pdf", batch_id=batch), done(idle, "b.pdf", batch_id=batch)
    loose = done(idle, "c.pdf")
    selected = start(idle, "txt", job_ids=[b]).json()
    assert selected["batch_id"] == batch
    assert start(idle, "txt", job_ids=[a, loose]).json()["batch_id"] is None  # mixed: no batch
    listed = idle.get("/api/ocr/exports", params={"batch_id": batch}).json()
    assert [e["export_id"] for e in listed] == [selected["export_id"]]


def test_download_works_as_a_plain_browser_navigation(client):
    job, _ = finished_zip(client, "txt", job_ids=[done(client, "a.pdf")])
    # What a link click sends: the session cookie, no Origin, navigation fetch metadata.
    response = client.get(job["download_url"], headers={
        "Accept": "text/html,application/xhtml+xml", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Site": "same-origin",
    })
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment;")
    assert zipfile.ZipFile(io.BytesIO(response.content)).testzip() is None
    # Without the session cookie: refused.
    client.cookies.clear()
    assert client.get(job["download_url"]).status_code == 401


def test_zip_labels_follow_the_requested_language(client):
    first = done(client, "letter.pdf")
    job, archive = finished_zip(client, "html", job_ids=[first], language="ms")
    assert "Halaman 1 daripada" in archive.read(f"{ROOT}/letter.html").decode("utf-8")
    assert start(client, "html", job_ids=[first], language="fr").status_code == 422
