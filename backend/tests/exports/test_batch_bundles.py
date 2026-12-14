"""Batch ZIPs: a LaTeX or Markdown export that comes as a ZIP (because the document has pictures)
is unpacked into its own folder, keeping ``images/`` so the paths in main.tex / the .md still work."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from app.services import exports
from app.services.export_worker import ROOT, ExportWorker
from app.storage.export_files import ExportFiles

from .fixtures import fixture


@pytest.fixture
def worker(tmp_path):
    files = ExportFiles(tmp_path)
    files.prepare()
    return ExportWorker(None, None, None, files, None)


def entries(worker, fid: str, fmt: str) -> tuple[str, dict[str, bytes]]:
    doc = fixture(fid)
    source = exports.ExportSource(job=doc.job, original_path=None, crops=doc.crops)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        main = worker._write_entries(archive, source, fmt, "site-visit")
    with zipfile.ZipFile(buffer) as archive:
        return main, {name: archive.read(name) for name in archive.namelist()}


@pytest.mark.parametrize(("fmt", "folder", "main_file", "pattern"), [
    ("tex", "site-visit-latex", "main.tex", r"\\includegraphics(?:\[[^\]]*\])?\{(images/[^}]+)\}"),
    ("md", "site-visit-md", "site-visit-ocr.md", r"\]\((images/[^)]+)\)"),
])
def test_a_bundle_is_unpacked_with_its_images_folder(worker, fmt, folder, main_file, pattern):
    main, files = entries(worker, "T23", fmt)
    assert main == f"{folder}/"
    prefix = f"{ROOT}/{folder}/"
    assert all(name.startswith(prefix) for name in files)
    names = {name[len(prefix):] for name in files}
    main_name = next(n for n in names if n.endswith(main_file.rsplit(".", 1)[1]) and "/" not in n)
    text = files[prefix + main_name].decode("utf-8")
    referenced = re.findall(pattern, text)
    assert len(referenced) == 8
    assert all(path in names for path in referenced), (referenced, sorted(names))


@pytest.mark.parametrize(("fmt", "name"), [("tex", "site-visit.tex"), ("md", "site-visit.md")])
def test_without_pictures_it_stays_one_file(worker, fmt, name):
    main, files = entries(worker, "T01", fmt)
    assert main == name and list(files) == [f"{ROOT}/{name}"]
    assert not files[f"{ROOT}/{name}"].startswith(b"PK")
