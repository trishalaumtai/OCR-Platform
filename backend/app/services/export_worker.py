"""Background ZIP exports: several documents in one download, built on disk, never in memory.

``POST /api/ocr/exports`` stores a ``queued`` export (storage/documents.py) and calls ``notify``. This
worker (one asyncio task in the single API process, started at startup like the dispatcher) claims
queued exports oldest first, at most EXPORT_CONCURRENCY at once, and builds each one:

1. for every document, in the order given: load it (the export's owner only); a document that is
   gone, not ``done``, or has nothing to export in this format is *skipped*; otherwise its picture
   crops are fetched (only if the format uses them; csv adds the document's key-information CSVs,
   when extracted, before its tables) and its export is generated in a worker thread
   into a scratch file, then copied into ``DATA_DIR/exports/<id>.zip.part`` in chunks;
2. the progress counts (completed / failed / skipped) are stored after every document, so the
   progress the user sees is real; a failing document never stops the others;
3. ``OCR_Batch_Results/batch_summary.json`` lists what happened to each document; the ZIP is closed,
   flushed to disk (fsync) and renamed to ``<id>.zip``; the export is ``done``.

If the export is deleted (or expires) while it is being built, the next progress update notices and
the partial file is removed. A shutdown cancels running builds; at the next startup ``recover`` puts
them back in the queue and removes partial files, so they are rebuilt from the start.

Logs carry export and job ids and counts only, never file names or document content.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import AsyncIterator

from ..config import Settings
from ..storage.documents import DocumentStore, format_time
from ..storage.export_files import ExportFiles
from ..storage.files import FileStore
from . import exports
from .export_support import UniqueNames, document_stem, original_path, prefetch_crops, safe_name
from .ocr_client import OcrClient

log = logging.getLogger(__name__)

ROOT = "OCR_Batch_Results"
# Formats whose export becomes a ZIP when the document has pictures -> the folder suffix in a batch.
BUNDLED = {"tex": "latex", "md": "md"}
SUMMARY_NAME = "batch_summary.json"
CHUNK = 1024 * 1024
ZIP_NAME = "OCR_Batch_Results.zip"


class _Abandoned(Exception):
    """The export was deleted or expired while it was being built."""


class _Runner:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.wake = asyncio.Event()
        self.runs: set[asyncio.Task] = set()


class ExportWorker:
    def __init__(
        self, client: OcrClient, store: DocumentStore, files: FileStore, export_files: ExportFiles, settings: Settings
    ) -> None:
        self.client = client
        self.store = store
        self.files = files
        self.export_files = export_files
        self.settings = settings
        self._runners: list[_Runner] = []

    # ── lifecycle ────────────────────────────────────────────────────────────

    async def recover(self) -> int:
        """At startup: exports the previous run was building go back to the queue, and every partial
        ZIP and scratch file is removed (one backend process: nothing else can be writing them)."""
        requeued = await self.store.requeue_running_exports()
        removed = await asyncio.to_thread(self.export_files.remove_partials)
        if requeued or removed:
            log.info("interrupted exports requeued", extra={"count": len(requeued), "files_removed": removed})
        return len(requeued)

    def notify(self) -> None:
        """A new export was queued: look for work now. Thread-safe."""
        for runner in list(self._runners):
            runner.loop.call_soon_threadsafe(runner.wake.set)

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        runner = _Runner()
        self._runners.append(runner)
        loop_task = asyncio.create_task(self._loop(runner))
        try:
            yield
        finally:
            self._runners.remove(runner)
            loop_task.cancel()
            await asyncio.gather(loop_task, return_exceptions=True)
            # Builds are cut off at shutdown; the next startup requeues them (``recover``).
            for run in list(runner.runs):
                run.cancel()
            await asyncio.gather(*runner.runs, return_exceptions=True)

    async def _loop(self, runner: _Runner) -> None:
        log.info("export worker started", extra={"concurrency": self.settings.export_concurrency})
        while True:
            runner.wake.clear()
            try:
                while len(runner.runs) < self.settings.export_concurrency:
                    export = await self.store.claim_next_export()
                    if export is None:
                        break
                    task = asyncio.create_task(self.build(export))
                    runner.runs.add(task)
                    task.add_done_callback(lambda t, r=runner: (r.runs.discard(t), r.wake.set()))
            except asyncio.CancelledError:
                raise
            except Exception:  # keep going after a bad round (e.g. the database was busy)
                log.exception("export claim failed")
            try:
                await asyncio.wait_for(runner.wake.wait(), timeout=self.settings.dispatch_interval_seconds)
            except TimeoutError:
                pass

    # ── building one export ──────────────────────────────────────────────────

    async def build(self, export: dict) -> str:
        """Build one claimed (``running``) export. Returns its final status: done, failed or abandoned."""
        export_id = export["id"]
        part = self.export_files.part_path(export_id)
        final = self.export_files.zip_path(export_id)
        try:
            size = await self._build_zip(export, part)
            await asyncio.to_thread(os.replace, part, final)
            done = await self.store.update_running_export(
                export_id, {"status": "done", "finished_at": format_time(self.store.now()), "size_bytes": size}
            )
            if not done:
                raise _Abandoned
            log.info("export finished", extra={"export_id": export_id})
            return "done"
        except _Abandoned:
            await asyncio.to_thread(self.export_files.remove, export_id)
            log.info("export abandoned (deleted or expired)", extra={"export_id": export_id})
            return "abandoned"
        except asyncio.CancelledError:
            await asyncio.shield(asyncio.to_thread(self.export_files.discard, part))
            raise
        except Exception as error:  # noqa: BLE001
            log.error("export failed", extra={"export_id": export_id, "error": type(error).__name__})
            await asyncio.to_thread(self.export_files.remove, export_id)
            await self.store.update_running_export(
                export_id, {"status": "failed", "error_code": "export_failed",
                            "finished_at": format_time(self.store.now())}
            )
            return "failed"

    async def _build_zip(self, export: dict, part: Path) -> int:
        export_id, fmt = export["id"], export["format"]
        part.parent.mkdir(parents=True, exist_ok=True)
        handle = await asyncio.to_thread(open, part, "wb")
        archive = zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True)
        counts = {"completed": 0, "failed": 0, "skipped": 0}
        items: list[dict] = []
        names = UniqueNames()
        names.take(PurePosixPath(SUMMARY_NAME).stem)  # no document may shadow the summary
        try:
            for job_id in export["job_ids"]:
                item = await self._add_document(
                    archive, job_id, export["owner"], fmt, names, export.get("language") or "en",
                    export.get("style") or "professional", export.get("repeats") or "leave_out",
                )
                items.append(item)
                counts[{"exported": "completed", "failed": "failed", "skipped": "skipped"}[item["status"]]] += 1
                if not await self.store.update_running_export(export_id, counts):
                    raise _Abandoned
            summary = {
                "export_id": export_id,
                "batch_id": export.get("batch_id"),
                "format": fmt,
                "submitted": len(export["job_ids"]),
                "exported": counts["completed"],
                "failed": counts["failed"],
                "skipped": counts["skipped"],
                "items": items,
            }
            text = json.dumps(summary, indent=2, ensure_ascii=False)
            await asyncio.to_thread(archive.writestr, f"{ROOT}/{SUMMARY_NAME}", text)
            await asyncio.to_thread(_close_and_sync, archive, handle)
        except BaseException:
            await asyncio.shield(asyncio.to_thread(_close_quietly, archive, handle))
            raise
        return part.stat().st_size

    async def _add_document(
        self, archive: zipfile.ZipFile, job_id: str, owner: str, fmt: str, names: UniqueNames, language: str = "en",
        style: str = "professional", repeats: str = "leave_out",
    ) -> dict:
        def outcome(status: str, reason: str | None = None, file: str | None = None) -> dict:
            return {"job_id": job_id, "file": file, "status": status, "reason": reason}

        job = await self.store.get_job(job_id, owner=owner)
        if job is None:
            return outcome("skipped", "not_found")
        if job.get("status") != "done" or not job.get("result"):
            return outcome("skipped", "not_done")
        original = original_path(job, self.files)
        try:
            if fmt in exports.FORMATS:
                reasons = await asyncio.to_thread(exports.availability, job, original_available=original is not None)
                if reasons.get(fmt):
                    return outcome("skipped", f"export_unavailable:{reasons[fmt]}")
                if fmt == "csv" and not exports.table_count(job) and not exports.key_information_csv(job):
                    return outcome("skipped", "export_unavailable:no_tables")
            crops = await prefetch_crops(self.client, job, fmt, self.store)
            source = exports.ExportSource(
                job=job, original_path=original, crops=crops, language=language, style=style, repeats=repeats
            )
            stem = names.take(document_stem(job))
            file = await asyncio.to_thread(self._write_entries, archive, source, fmt, stem)
            return outcome("exported", file=file)
        except exports.ExportUnavailable as error:
            return outcome("skipped", f"export_unavailable:{error.reason}")
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 (one document never stops the others)
            log.warning("document export failed", extra={"job_id": job_id, "error": type(error).__name__})
            return outcome("failed", "export_failed")

    # ── in a worker thread ───────────────────────────────────────────────────

    def _write_entries(self, archive: zipfile.ZipFile, source, fmt: str, stem: str) -> str:  # noqa: ANN001
        """Add one document's entries; returns the main entry's name (relative to ROOT)."""
        if fmt == "csv":
            first = None
            # Key information first (when extracted): "<name>-key-information.csv" (+ "-line-items.csv").
            for leaf, data in exports.key_information_csv(source.job, source.language):
                name = f"{stem}-{leaf}"
                archive.writestr(f"{ROOT}/{name}", data)
                first = first or name
            for table in range(1, exports.table_count(source.job) + 1):
                name = f"{stem}-table-{table}.csv"
                try:
                    self._add_generated(archive, f"{ROOT}/{name}", source, fmt, table=table)
                except exports.ExportUnavailable as error:
                    if error.reason != "no_tables":
                        raise
                    continue  # this table is not a grid: leave it out, keep the others' numbers
                first = first or name
            if first is None:  # availability said there were tables or key information
                raise RuntimeError("nothing to export")
            return first
        if fmt == "images":
            folder = f"{stem}-images"
            self._add_unpacked(archive, folder, self._generate(source, "images", None))
            return f"{folder}/"
        name = f"{stem}.{fmt}"
        if fmt in BUNDLED:
            # LaTeX and Markdown with pictures come as a ZIP (main file + images/): unpacked into
            # "<stem>-latex/" or "<stem>-md/", keeping its folders so the image paths still work.
            scratch = self._generate(source, fmt, None)
            if zipfile.is_zipfile(scratch):
                folder = f"{stem}-{BUNDLED[fmt]}"
                self._add_unpacked(archive, folder, scratch, keep_folders=True)
                return f"{folder}/"
            try:
                archive.write(scratch, arcname=f"{ROOT}/{name}")
            finally:
                self.export_files.discard(scratch)
            return name
        self._add_generated(archive, f"{ROOT}/{name}", source, fmt)
        return name

    def _generate(self, source, fmt: str, table: int | None) -> Path:  # noqa: ANN001
        scratch = self.export_files.new_temp_path()
        try:
            with scratch.open("wb") as out:
                exports.write_export(source, fmt, out, table=table)
        except BaseException:
            self.export_files.discard(scratch)
            raise
        return scratch

    def _add_generated(self, archive: zipfile.ZipFile, entry: str, source, fmt: str, *, table: int | None = None) -> None:  # noqa: ANN001
        scratch = self._generate(source, fmt, table)
        try:
            archive.write(scratch, arcname=entry)  # streamed from the scratch file in chunks
        finally:
            self.export_files.discard(scratch)

    def _add_unpacked(self, archive: zipfile.ZipFile, folder: str, scratch: Path, *, keep_folders=False) -> None:
        """An export that is itself a ZIP (``scratch``, discarded afterwards): copy its files into
        ``<folder>/`` with safe names. ``keep_folders`` keeps one level of safe subfolders (the
        ``images/`` that a LaTeX or Markdown file refers to); otherwise every file goes in ``folder``."""
        try:
            names_in: dict[str, UniqueNames] = {}
            with zipfile.ZipFile(scratch) as inner:
                for info in inner.infolist():
                    if info.is_dir():
                        continue
                    parts = [p for p in PurePosixPath(info.filename.replace("\\", "/")).parts if p not in ("", ".", "..")]
                    if not parts:
                        continue
                    leaf = parts[-1]
                    sub = safe_name(parts[-2], fallback="files") if keep_folders and len(parts) > 1 else ""
                    base, dot, ext = leaf.rpartition(".")
                    if not dot:
                        base, ext = leaf, ""
                    ext = safe_name(ext, fallback="")
                    suffix = f".{ext}" if ext else ""
                    name = names_in.setdefault(sub, UniqueNames()).take(safe_name(base, fallback="file"), suffix) + suffix
                    entry = f"{ROOT}/{folder}/{sub}/{name}" if sub else f"{ROOT}/{folder}/{name}"
                    with inner.open(info) as src, archive.open(
                        entry, "w", force_zip64=info.file_size > 2**31
                    ) as dst:
                        shutil.copyfileobj(src, dst, CHUNK)
        finally:
            self.export_files.discard(scratch)


def _close_and_sync(archive: zipfile.ZipFile, handle) -> None:  # noqa: ANN001
    archive.close()
    handle.flush()
    os.fsync(handle.fileno())
    handle.close()


def _close_quietly(archive: zipfile.ZipFile, handle) -> None:  # noqa: ANN001
    try:
        archive.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        handle.close()
    except Exception:  # noqa: BLE001
        pass
