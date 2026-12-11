"""Load and recovery measurements for uploads, the job queue and batches: FAKE OCR SERVICE ONLY.

    .venv/bin/python -m scripts.perf_batches                 # every scenario, results printed as Markdown
    .venv/bin/python -m scripts.perf_batches --json out.json # also save the raw numbers

What it does: starts its own backend (uvicorn, one process, as in production) on a free port with a
throwaway DATA_DIR and a throwaway PostgreSQL schema (in PERF_DATABASE_URL, by default the tests'
database ocr_platform_test; dropped afterwards), connected to the test-only fake OCR service
(tests/fakes/, started on its own free port) and the default concurrency limits, creates test
accounts there, and drives it over HTTP with synthetic documents (blank PDF pages, generated images).
Nothing is sent to a real OCR service, and the user's own backend and data are never touched.

What the numbers mean (and do not mean): the fake OCR service answers each document after a fixed
delay (FAKE_OCR_DELAY), whatever its page count. So "processing time" here is the platform's own
overhead plus that fixed delay: it measures the upload path, the queue, the dispatcher, PostgreSQL and
the memory/responsiveness of the API process, NOT how long the real OCR service takes per page.
Real OCR is far slower per page; with the real service the queue waits grow accordingly.

Measured per scenario: acceptance time (POST answered with 202), queue wait (queued -> started),
processing time (started -> finished), total completion (first upload -> last result), the API
process's peak resident memory, and responsiveness (latency of GET /api/health sampled every
100 ms while the scenario runs).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parent.parent
PASSWORD = "perf test password"
ORIGIN = "http://localhost:5173"
FAKE_OCR_DELAY = 1.0  # seconds per document in the fake OCR service


# ── synthetic documents ──────────────────────────────────────────────────────


def pdf(pages: int, pad_bytes: int = 0) -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    if pad_bytes:  # a realistic file size: an embedded attachment, ignored by the page count
        writer.add_attachment("padding.bin", os.urandom(pad_bytes))
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def png(width: int, height: int) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (250, 246, 235)).save(buffer, "PNG")
    return buffer.getvalue()


# ── the backend under test ───────────────────────────────────────────────────


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PERF_DATABASE_URL = os.environ.get(
    "PERF_DATABASE_URL", os.environ.get("TEST_DATABASE_URL", "postgresql://ocr_platform@localhost:5432/ocr_platform_test")
)


def perf_schema(data_dir: Path) -> str:
    """Each throwaway data folder gets its own PostgreSQL schema (dropped at the end)."""
    return "perf_" + hashlib.sha1(str(data_dir).encode()).hexdigest()[:20]


def drop_perf_schemas() -> None:
    import psycopg
    from psycopg import sql

    with psycopg.connect(PERF_DATABASE_URL, autocommit=True) as connection:
        for (name,) in connection.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'perf\\_%'").fetchall():
            connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))


class FakeOcr:
    """The test-only fake OCR service (python -m tests.fakes.serve) on free ports."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.process: subprocess.Popen | None = None

    def start(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "tests.fakes.serve", "--ocr-port", str(self.port), "--llm-port", str(free_port()),
             "--ocr-delay", str(self.delay)],
            cwd=BACKEND, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{self.url}/health", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("fake OCR service did not start")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=20)


class Backend:
    def __init__(self, data_dir: Path, ocr_delay: float = FAKE_OCR_DELAY, **env: str) -> None:
        self.data_dir = data_dir
        self.port = free_port()
        self.ocr = FakeOcr(ocr_delay)
        self.env = {
            **os.environ,
            "DATA_DIR": str(data_dir),
            "DATABASE_URL": PERF_DATABASE_URL,
            "DATABASE_SCHEMA": perf_schema(data_dir),
            "APP_ENV": "development",
            "OCR_SERVICE_URL": self.ocr.url,
            "OCR_SERVICE_API_KEY": "",
            "LLM_ENABLED": "false",
            "CORS_ORIGINS": ORIGIN,
            "OCR_DAILY_PAGE_QUOTA": "1000000",
            "OCR_USER_RATE_LIMIT_PER_MINUTE": "100000",
            "OCR_IP_RATE_LIMIT_PER_MINUTE": "100000",
            "LOGIN_RATE_LIMIT_PER_MINUTE": "100000",
            "MAX_QUEUED_JOBS_PER_USER": "200",
            "LOG_LEVEL": "WARNING",
            **env,
        }
        self.process: subprocess.Popen | None = None
        self.url = f"http://127.0.0.1:{self.port}/api"

    def start(self) -> None:
        if self.ocr.process is None:  # started once; a backend restart keeps the same OCR service
            self.ocr.start()
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port), "--no-proxy-headers",
             "--log-level", "warning"],
            cwd=BACKEND, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{self.url}/health", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("backend did not start")

    def kill(self) -> None:
        """A crash: no graceful shutdown."""
        if self.process:
            self.process.send_signal(signal.SIGKILL)
            self.process.wait()

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=20)
        self.ocr.stop()

    def rss_mb(self) -> float:
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(self.process.pid)], capture_output=True, text=True)
        return int(out.stdout.strip() or 0) / 1024


def create_users(data_dir: Path, names: list[str]) -> None:
    sys.path.insert(0, str(BACKEND))
    from app.config import Settings
    from app.services.identity import hash_password
    from app.storage.accounts import AccountStore
    from app.storage.connections import Database
    from app.storage.documents import DocumentStore

    settings = Settings(_env_file=None, data_dir=data_dir)
    database = Database(PERF_DATABASE_URL, schema=perf_schema(data_dir))
    DocumentStore(database, retention_seconds=settings.retention_hours * 3600).prepare()
    accounts = AccountStore(database)
    accounts.prepare()
    hashed = hash_password(PASSWORD)
    for name in names:
        accounts.create_user(name, hashed)
    database.close()


class Monitor:
    """Samples the API process's memory and /health latency while a scenario runs."""

    def __init__(self, backend: Backend) -> None:
        self.backend = backend
        self.rss: list[float] = []
        self.health_ms: list[float] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> Monitor:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()

    def _run(self) -> None:
        with httpx.Client(timeout=10) as client:
            while not self._stop.is_set():
                try:
                    self.rss.append(self.backend.rss_mb())
                    started = time.perf_counter()
                    client.get(f"{self.backend.url}/health")
                    self.health_ms.append((time.perf_counter() - started) * 1000)
                except Exception:
                    pass
                self._stop.wait(0.1)


# ── a user, as the browser does it ───────────────────────────────────────────


async def sign_in(base: str, name: str) -> httpx.AsyncClient:
    client = httpx.AsyncClient(base_url=base, timeout=120, headers={"Origin": ORIGIN})
    response = await client.post("/auth/login", json={"username": name, "password": PASSWORD})
    response.raise_for_status()
    return client


async def run_batch(client: httpx.AsyncClient, files: list[tuple[str, bytes]], *, concurrency: int = 2) -> dict:
    """Create a batch and upload its files two at a time; return acceptance times and outcomes."""
    created = await client.post("/ocr/batches", json={"goal": "text_only", "planned_documents": len(files)})
    created.raise_for_status()
    batch_id = created.json()["batch_id"]
    accept_ms: list[float] = []
    refused: list[str] = []
    queue = list(enumerate(files))

    async def worker() -> None:
        while queue:
            index, (name, data) = queue.pop(0)
            started = time.perf_counter()
            answer = await client.post(
                "/ocr/process",
                files={"document": (name, data, "application/pdf" if name.endswith(".pdf") else "image/png")},
                data={"batch_id": batch_id},
                headers={"Idempotency-Key": f"perf-{batch_id}-{index}"},
            )
            accept_ms.append((time.perf_counter() - started) * 1000)
            if answer.status_code != 202:
                refused.append(answer.json()["error"]["code"])

    await asyncio.gather(*(worker() for _ in range(concurrency)))
    await client.post(f"/ocr/batches/{batch_id}/uploads-finished")
    return {"batch_id": batch_id, "accept_ms": accept_ms, "refused": refused}


async def wait_batch(client: httpx.AsyncClient, batch_id: str, timeout: float = 600) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        batch = (await client.get(f"/ocr/batches/{batch_id}")).json()
        if batch["finished"] or time.monotonic() > deadline:
            return batch
        await asyncio.sleep(0.25)


def seconds_between(a: str | None, b: str | None) -> float | None:
    if not a or not b:
        return None
    fmt = "%Y-%m-%dT%H:%M:%S.%fZ"
    return (datetime.strptime(b, fmt) - datetime.strptime(a, fmt)).total_seconds()


def stats(values: list[float]) -> dict:
    values = [v for v in values if v is not None]
    if not values:
        return {}
    ordered = sorted(values)
    return {
        "p50": round(statistics.median(ordered), 2),
        "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 2),
        "max": round(ordered[-1], 2),
    }


def summarise(name: str, uploads: list[dict], batches: list[dict], elapsed: float, monitor: Monitor, **extra) -> dict:
    items = [item for batch in batches for item in batch["items"]]
    return {
        "scenario": name,
        "documents": len(items),
        "pages": sum(item.get("pages") or 0 for item in items),
        "done": sum(item["status"] == "done" for item in items),
        "failed": sum(item["status"] == "failed" for item in items),
        "refused_at_upload": [code for upload in uploads for code in upload["refused"]],
        "acceptance_ms": stats([ms for upload in uploads for ms in upload["accept_ms"]]),
        "queue_wait_s": stats([seconds_between(i.get("created_at"), i.get("started_at")) for i in items]),
        "processing_s": stats([seconds_between(i.get("started_at"), i.get("completed_at")) for i in items]),
        "total_s": round(elapsed, 2),
        "peak_rss_mb": round(max(monitor.rss or [0]), 1),
        "health_ms": stats(monitor.health_ms),
        **extra,
    }


# ── scenarios ────────────────────────────────────────────────────────────────


async def batch_scenario(backend: Backend, name: str, users: dict[str, list[tuple[str, bytes]]]) -> dict:
    clients = {user: await sign_in(backend.url, user) for user in users}
    with Monitor(backend) as monitor:
        started = time.perf_counter()
        uploads = await asyncio.gather(*(run_batch(clients[u], files) for u, files in users.items()))
        batches = await asyncio.gather(
            *(wait_batch(clients[u], up["batch_id"]) for u, up in zip(users, uploads, strict=True))
        )
        elapsed = time.perf_counter() - started
    for client in clients.values():
        await client.aclose()
    return summarise(name, uploads, batches, elapsed, monitor)


async def invalid_files(backend: Backend) -> dict:
    client = await sign_in(backend.url, "perf-a")
    cases = {
        "corrupt PDF": ("broken.pdf", b"%PDF-1.7\n" + os.urandom(4000)),
        "renamed .exe": ("virus.pdf", b"MZ" + os.urandom(2000)),
        "damaged PNG": ("bad.png", b"\x89PNG\r\n\x1a\n" + os.urandom(100)),
        "empty file": ("empty.pdf", b""),
        "51 pages": ("long.pdf", pdf(51)),
        "51 MB file": ("huge.pdf", pdf(1, pad_bytes=51 * 1024 * 1024)),
        "decompression bomb (PNG claiming 100000x100000)": ("bomb.png", _png_header(100_000, 100_000)),
    }
    rows = {}
    for label, (name, data) in cases.items():
        started = time.perf_counter()
        try:
            answer = await client.post("/ocr/process", files={"document": (name, data, "application/octet-stream")})
            outcome = {"status": answer.status_code, "code": answer.json()["error"]["code"]}
        except httpx.TransportError:
            # The upload gate answered 413 from Content-Length and closed the connection before the
            # body was read; a client still sending sees the connection closed.
            outcome = {"status": "413 before the body was read (connection closed)", "code": "file_too_large"}
        rows[label] = {**outcome, "ms": round((time.perf_counter() - started) * 1000, 1)}
    # Batch limits: an 11th document, and more than 500 pages in one batch.
    created = (await client.post("/ocr/batches", json={"goal": "text_only", "planned_documents": 10})).json()
    small = pdf(1)
    for index in range(10):
        await client.post("/ocr/process", files={"document": (f"d{index}.pdf", small, "application/pdf")},
                          data={"batch_id": created["batch_id"]})
    eleventh = await client.post("/ocr/process", files={"document": ("d10.pdf", small, "application/pdf")},
                                 data={"batch_id": created["batch_id"]})
    rows["11th document in a batch"] = {"status": eleventh.status_code, "code": eleventh.json()["error"]["code"]}
    over = await client.post("/ocr/batches", json={"goal": "text_only", "planned_documents": 11})
    rows["batch planned with 11 documents"] = {"status": over.status_code, "code": over.json()["error"]["code"]}
    await client.aclose()
    return {"scenario": "invalid files and limits", "cases": rows}


def _png_header(width: int, height: int) -> bytes:
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" * 16)) + chunk(b"IEND", b""))


async def refresh_during_processing(backend: Backend) -> dict:
    """The browser is closed mid-batch; a new session (same account) picks the batch up."""
    first = await sign_in(backend.url, "perf-b")
    upload = await run_batch(first, [(f"r{i}.pdf", pdf(10)) for i in range(6)])
    await first.aclose()  # "the tab is closed"
    started = time.perf_counter()
    second = await sign_in(backend.url, "perf-b")  # "the page is opened again"
    snapshot = (await second.get(f"/ocr/batches/{upload['batch_id']}")).json()
    reload_ms = (time.perf_counter() - started) * 1000
    final = await wait_batch(second, upload["batch_id"])
    await second.aclose()
    return {
        "scenario": "browser refresh during processing",
        "documents_seen_after_reload": snapshot["documents"],
        "counts_after_reload": snapshot["counts"],
        "reload_ms": round(reload_ms, 1),
        "finished": final["finished"],
        "done": final["counts"]["done"],
    }


async def restart_during_processing(data_dir: Path) -> dict:
    """The API process is killed (SIGKILL) while documents are queued and running, then restarted."""
    backend = Backend(data_dir, ocr_delay=3.0)
    backend.start()
    client = await sign_in(backend.url, "perf-c")
    upload = await run_batch(client, [(f"k{i}.pdf", pdf(5)) for i in range(8)])
    await asyncio.sleep(1.0)  # two documents are being sent, six are waiting
    before = (await client.get(f"/ocr/batches/{upload['batch_id']}")).json()
    pages_before = (await client.get("/account/usage")).json()["pages_used"]
    cookies = dict(client.cookies)
    await client.aclose()
    backend.kill()
    started = time.perf_counter()
    backend.start()
    restart_s = time.perf_counter() - started
    client = httpx.AsyncClient(base_url=backend.url, timeout=60, headers={"Origin": ORIGIN}, cookies=cookies)
    final = await wait_batch(client, upload["batch_id"], timeout=120)
    pages_after = (await client.get("/account/usage")).json()["pages_used"]
    await client.aclose()
    backend.stop()
    interrupted = [i for i in final["items"] if i.get("error_code") == "job_not_submitted"]
    return {
        "scenario": "backend restart during processing",
        "counts_before_kill": before["counts"],
        "restart_s": round(restart_s, 2),
        "counts_after_restart": final["counts"],
        "interrupted_not_resent": len(interrupted),
        "interrupted_attempts": sorted({i["attempts"] for i in interrupted}),
        "pages_charged_before": pages_before,
        "pages_charged_after": pages_after,
    }


# ── main ─────────────────────────────────────────────────────────────────────


async def main(save: Path | None) -> None:
    root = Path(tempfile.mkdtemp(prefix="ocr-perf-"))
    results: list[dict] = []
    try:
        data_dir = root / "data"
        users = ["perf-a", "perf-b", "perf-u1", "perf-u2", "perf-u3", "perf-u4"]
        create_users(data_dir, users)
        backend = Backend(data_dir)
        backend.start()
        try:
            fifty = pdf(50)
            mixed = [
                ("m1.pdf", pdf(1)), ("m2.pdf", pdf(3)), ("m3.pdf", pdf(12)), ("m4.pdf", pdf(50)),
                ("m5.pdf", pdf(25, pad_bytes=8 * 1024 * 1024)), ("m6.pdf", pdf(2, pad_bytes=20 * 1024 * 1024)),
                ("m7.png", png(640, 480)), ("m8.png", png(4000, 3000)), ("m9.pdf", pdf(40)), ("m10.pdf", pdf(8)),
            ]
            results.append(await batch_scenario(backend, "1 x 50 pages", {"perf-a": [("a.pdf", fifty)]}))
            results.append(await batch_scenario(backend, "5 x 50 pages", {"perf-a": [(f"f{i}.pdf", fifty) for i in range(5)]}))
            results.append(await batch_scenario(backend, "10 x 50 pages", {"perf-a": [(f"t{i}.pdf", fifty) for i in range(10)]}))
            results.append(await batch_scenario(backend, "10 mixed (1-50 pages, up to 20 MB, images)", {"perf-a": mixed}))
            results.append(await batch_scenario(
                backend, "4 users x 5 x 20 pages at once",
                {u: [(f"{u}-{i}.pdf", pdf(20)) for i in range(5)] for u in ["perf-u1", "perf-u2", "perf-u3", "perf-u4"]},
            ))
            results.append(await invalid_files(backend))
            results.append(await refresh_during_processing(backend))
        finally:
            backend.stop()
        restart_dir = root / "restart-data"  # its own folder: nothing left over from the scenarios above
        create_users(restart_dir, ["perf-c"])
        results.append(await restart_during_processing(restart_dir))
    finally:
        shutil.rmtree(root, ignore_errors=True)
        drop_perf_schemas()
    report(results)
    if save:
        save.write_text(json.dumps(results, indent=2))


def report(results: list[dict]) -> None:
    print(f"\nFAKE OCR SERVICE measurements ({FAKE_OCR_DELAY} s per document; not real OCR).\n")
    print("| Scenario | Docs | Pages | Done/failed | Acceptance ms p50/p95/max | Queue wait s p50/max | "
          "Processing s p50/max | Total s | Peak RSS MB | /health ms p50/p95/max |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in results:
        if "acceptance_ms" not in r:
            continue
        a, q, p, h = r["acceptance_ms"], r["queue_wait_s"], r["processing_s"], r["health_ms"]
        print(f"| {r['scenario']} | {r['documents']} | {r['pages']} | {r['done']}/{r['failed']} | "
              f"{a.get('p50')}/{a.get('p95')}/{a.get('max')} | {q.get('p50')}/{q.get('max')} | "
              f"{p.get('p50')}/{p.get('max')} | {r['total_s']} | {r['peak_rss_mb']} | "
              f"{h.get('p50')}/{h.get('p95')}/{h.get('max')} |")
    for r in results:
        if "acceptance_ms" in r:
            continue
        print(f"\n{r['scenario']}:")
        print(json.dumps({k: v for k, v in r.items() if k != "scenario"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--json", type=Path, help="also save the raw results here")
    asyncio.run(main(parser.parse_args().json))
