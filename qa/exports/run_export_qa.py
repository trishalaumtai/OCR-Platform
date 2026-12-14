"""Export QA: write sample files and measure export performance on the synthetic fixtures.

Run from the repository root with the backend's virtual environment:

    backend/.venv/Scripts/python.exe qa/exports/run_export_qa.py            (Windows)
    backend/.venv/bin/python qa/exports/run_export_qa.py                    (Linux)

Writes:
    qa/exports/samples/<fixture>/<fixture>.<ext>            one file per format
    qa/exports/samples/presets/<fixture>-<style>.<ext>      Word, Excel and HTML in each style preset
    qa/exports/benchmark_results.json                       measured timings, sizes and memory

Every document here is synthetic (backend/tests/exports/fixtures.py). Nothing is sent to an OCR or
AI service, and nothing reads a real customer document. Timings are wall-clock measurements on the
machine that runs the script; they are recorded with that machine's description.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import platform
import statistics
import sys
import tempfile
import time
import tracemalloc
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services import export_worker as worker_module  # noqa: E402
from app.services import exports  # noqa: E402
from app.services.exports import ExportSource, ExportUnavailable, write_export  # noqa: E402
from app.storage.export_files import ExportFiles  # noqa: E402
from tests.exports import fixtures as fx  # noqa: E402

HERE = Path(__file__).resolve().parent
SAMPLES = HERE / "samples"
EXT = {"images": "zip"}

SAMPLE_FIXTURES = ["T01", "T02", "T03", "T05", "T07", "T08", "T09", "T13", "T15", "T23", "T24"]
PRESET_FIXTURES = ["T03", "T13"]
STYLED = ["docx", "xlsx", "html"]

BENCH_FIXTURES = {"T01": "short letter (1 page)", "T04": "300-row table over 3 pages",
                  "T22": "50 pages of text with 10 tables", "T23": "8 pictures (two 2400x1600)"}
RUNS = 5


_ORIGINALS: dict[str, Path] = {}
_SCANS = Path(tempfile.mkdtemp(prefix="export-qa-scans-"))


def original_for(fixture: fx.Fixture) -> Path:
    """A synthetic "scan" for the searchable-PDF export: one A4 page image (150 dpi, light grey
    bands standing in for print) per page of the fixture. Made once per fixture, in a temp folder."""
    if fixture.id not in _ORIGINALS:
        from PIL import Image, ImageDraw

        pages = []
        for n in range(len(fixture.job["result"]["pages"])):
            image = Image.new("RGB", (1240, 1754), "white")
            draw = ImageDraw.Draw(image)
            for y in range(160, 1600, 60):
                draw.rectangle((150, y, 1090 - (n * 37 + y) % 300, y + 18), fill=(205, 205, 205))
            pages.append(image)
        path = _SCANS / f"{fixture.id}.pdf"
        pages[0].save(path, save_all=True, append_images=pages[1:], resolution=150)
        _ORIGINALS[fixture.id] = path
    return _ORIGINALS[fixture.id]


def write(fixture: fx.Fixture, fmt: str, *, style="professional", table=None) -> bytes:
    out = io.BytesIO()
    original = original_for(fixture) if fmt == "pdf" and fixture.job["result"]["pages"] else None
    source = ExportSource(job=fixture.job, original_path=original, crops=fixture.crops, style=style)
    write_export(source, fmt, out, table=table)
    return out.getvalue()


def samples() -> list[dict]:
    written = []
    for fid in SAMPLE_FIXTURES:
        fixture = fx.fixture(fid)
        folder = SAMPLES / fid
        folder.mkdir(parents=True, exist_ok=True)
        for fmt in exports.FORMATS:
            entry = {"fixture": fid, "format": fmt}
            try:
                data = write(fixture, fmt, table=1 if fmt == "csv" else None)
            except ExportUnavailable as error:
                entry["skipped"] = error.reason
            else:
                ext = "zip" if data[:2] == b"PK" and fmt in ("tex", "md", "images", "csv") else EXT.get(fmt, fmt)
                path = folder / f"{fid}.{ext}" if ext == EXT.get(fmt, fmt) else folder / f"{fid}-{fmt}.{ext}"
                path.write_bytes(data)
                entry.update(file=path.relative_to(HERE).as_posix(), bytes=len(data))
            written.append(entry)
    presets = SAMPLES / "presets"
    presets.mkdir(parents=True, exist_ok=True)
    for fid in PRESET_FIXTURES:
        fixture = fx.fixture(fid)
        for style in ("professional", "minimal", "original"):
            for fmt in STYLED:
                data = write(fixture, fmt, style=style)
                path = presets / f"{fid}-{style}.{fmt}"
                path.write_bytes(data)
                written.append({"fixture": fid, "format": fmt, "style": style,
                                "file": path.relative_to(HERE).as_posix(), "bytes": len(data)})
    return written


def bench_one(fixture: fx.Fixture, fmt: str) -> dict:
    try:
        data = write(fixture, fmt, table=1 if fmt == "csv" else None)
    except ExportUnavailable as error:
        return {"skipped": error.reason}
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        write(fixture, fmt, table=1 if fmt == "csv" else None)
        times.append(time.perf_counter() - start)
    tracemalloc.start()
    write(fixture, fmt, table=1 if fmt == "csv" else None)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"runs": RUNS, "median_ms": round(statistics.median(times) * 1000, 1),
            "min_ms": round(min(times) * 1000, 1), "max_ms": round(max(times) * 1000, 1),
            "output_bytes": len(data), "peak_python_alloc_mb": round(peak / 2**20, 2)}


class _Store:
    """Stands in for the database during the ZIP benchmark: serves the fixture jobs."""

    def __init__(self, jobs: dict[str, dict]):
        self.jobs = jobs

    async def get_job(self, job_id, owner=None):
        return self.jobs.get(job_id)

    def now(self):
        return datetime.now(timezone.utc)

    async def update_running_export(self, export_id, values):
        return True


def bench_zip(fmt: str, documents: list[fx.Fixture]) -> dict:
    jobs, crops = {}, {}
    for n, fixture in enumerate(documents):
        job = dict(fixture.job, id=f"job-bench-{n:03d}", file=dict(fixture.job["file"], stored_as=None,
                                                                    name=f"document-{n:03d}.pdf"))
        job["result"] = dict(job["result"], document_name=f"document-{n:03d}.pdf")
        jobs[job["id"]] = job
        crops[job["id"]] = fixture.crops

    async def fake_prefetch(client, job, fmt, store):  # pictures come from the fixture, not a service
        return crops[job["id"]]

    original = worker_module.prefetch_crops
    worker_module.prefetch_crops = fake_prefetch
    try:
        with tempfile.TemporaryDirectory() as tmp:
            files = ExportFiles(Path(tmp))
            files.prepare()
            worker = worker_module.ExportWorker(None, _Store(jobs), None, files, None)
            export = {"id": "0" * 32, "format": fmt, "owner": "owner-secret", "job_ids": list(jobs),
                      "language": "en", "style": "professional"}
            start = time.perf_counter()
            status = asyncio.run(worker.build(export))
            elapsed = time.perf_counter() - start
            path = files.zip_path(export["id"])
            size = path.stat().st_size if path.exists() else 0
            entries = len(zipfile.ZipFile(path).namelist()) if path.exists() else 0
    finally:
        worker_module.prefetch_crops = original
    return {"documents": len(documents), "status": status, "seconds": round(elapsed, 2), "zip_bytes": size,
            "entries": entries}


def benchmarks() -> dict:
    per_format = {}
    for fid, label in BENCH_FIXTURES.items():
        fixture = fx.fixture(fid)
        per_format[fid] = {"description": label, "formats": {fmt: bench_one(fixture, fmt) for fmt in exports.FORMATS}}
    mix = [fx.fixture(fid) for fid in ("T01", "T02", "T03", "T05", "T08", "T13", "T14", "T15", "T23", "T04")]
    batch = [mix[n % len(mix)] for n in range(20)]
    # Searchable PDF is left out here: it needs each document's stored original, which this
    # stand-in store does not have (it is measured per document above, with synthetic scans).
    zips = {fmt: bench_zip(fmt, batch) for fmt in ("docx", "xlsx", "csv", "md", "html", "images")}
    return {"per_document": per_format, "batch_zip_20_documents": zips}


def machine() -> dict:
    return {"python": platform.python_version(), "platform": platform.platform(), "processor": platform.processor(),
            "cpu_count": os.cpu_count()}


def main() -> None:
    written = samples()
    results = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "measured": True,
        "note": "Wall-clock measurements of this script on the machine described; synthetic fixtures only. "
                "peak_python_alloc_mb is Python allocations seen by tracemalloc (not whole-process memory). "
                "Batch ZIP timings exclude the database and the OCR service (a stand-in store serves the jobs). "
                "Searchable PDF uses synthetic scans (one 150-dpi A4 image page per page), not real scans.",
        "machine": machine(),
        "benchmarks": benchmarks(),
        "samples": written,
    }
    (HERE / "benchmark_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {sum(1 for w in written if 'file' in w)} samples and benchmark_results.json")


if __name__ == "__main__":
    main()
