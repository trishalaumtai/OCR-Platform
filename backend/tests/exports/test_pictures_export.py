"""Extracted pictures export ("images"): Extracted_Images/page_NNN_figure_NNN.ext with the original
bytes, manifest.json and descriptions.txt; refused without pictures."""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile

import pytest
from PIL import Image

from app.services.exports import ExportUnavailable, availability, export_filename, needed_crops

from .fixtures import SERVICE_JOB, Fixture, all_fixtures, el, job_of, page, picture_png
from .harness import export

FIXTURES = {f.id: f for f in all_fixtures()}
NAME = re.compile(r"^Extracted_Images/page_\d{3}_figure_\d{3}(_\d+)?\.(png|jpg|gif|webp|bmp|tif)$")


def unpack(data: bytes) -> tuple[dict[str, bytes], dict]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {n: archive.read(n) for n in archive.namelist()}
    return files, json.loads(files["manifest.json"])


@pytest.mark.parametrize("fid", [fid for fid, f in FIXTURES.items()])
def test_every_fixture(fid):
    fixture = FIXTURES[fid]
    if not fixture.pictures:
        assert availability(fixture.job, original_available=False)["images"] == "no_images"
        with pytest.raises(ExportUnavailable) as caught:
            export(fixture, "images")
        assert caught.value.reason == "no_images"
        return
    data, info = export(fixture, "images")
    assert info.media_type == "application/zip" and info.filename == export_filename(fixture.job, "images")
    files, manifest = unpack(data)
    images = [n for n in files if n.startswith("Extracted_Images/")]
    assert len(images) == fixture.pictures and all(NAME.match(n) for n in images)
    assert set(files) == set(images) | {"manifest.json", "descriptions.txt"}
    # Unique without the folder too (the batch ZIP flattens it).
    assert len({n.rsplit("/", 1)[1] for n in images}) == len(images)
    # Original bytes, in page order.
    assert sorted(files[n] for n in images) == sorted(fixture.crops.values())
    entries = manifest["pictures"]
    assert manifest["schema_version"] == "1.0" and manifest["folder"] == "Extracted_Images"
    assert manifest["document"] == fixture.job["file"]["name"]
    assert [e["path"] for e in entries] == sorted(images)
    for entry in entries:
        data = files[entry["path"]]
        assert entry["sha256"] == hashlib.sha256(data).hexdigest() and entry["bytes"] == len(data)
        with Image.open(io.BytesIO(data)) as image:
            assert (entry["width"], entry["height"]) == image.size
        assert entry["file"] == entry["path"].rsplit("/", 1)[1]
        assert entry["available"] is True and entry["format"] == "png" and entry["media_type"] == "image/png"
        assert set(entry["bbox"]) == {"xmin", "ymin", "xmax", "ymax"}
        assert entry["description_generated"] is bool(entry["description"])


def test_numbering_captions_and_descriptions():
    files, manifest = unpack(export(FIXTURES["T23"], "images")[0])
    entries = manifest["pictures"]
    assert [(e["page"], e["figure"]) for e in entries] == [(1, 1), (1, 2), (1, 3), (1, 4), (2, 1), (2, 2), (2, 3), (2, 4)]
    assert [e["caption"] for e in entries] == [f"Photo {n}: site visit, area {chr(65 + n - 1)}" for n in range(1, 9)]
    assert [e["description"] for e in entries] == [f"Photo {n} of the site visit." if n % 2 else None for n in range(1, 9)]
    assert [e["description_generated"] for e in entries] == [n % 2 == 1 for n in range(1, 9)]
    assert (entries[0]["width"], entries[0]["height"]) == (2400, 1600)
    notes = files["descriptions.txt"].decode("utf-8")
    assert "page_001_figure_001.png\nCaption: Photo 1: site visit, area A\nImage description (generated): Photo 1" in notes


def test_no_caption_or_description_is_invented():
    _, manifest = unpack(export(FIXTURES["T11"], "images")[0])
    (entry,) = manifest["pictures"]
    assert entry["caption"] is None and entry["description_generated"] is True and entry["text_in_image"] is None
    _, plant = unpack(export(FIXTURES["T10"], "images")[0])
    assert plant["pictures"][0]["description"] is None and plant["pictures"][0]["description_generated"] is False
    assert plant["pictures"][0]["caption"].startswith("Figure 1: Parts of a flowering plant")


def test_caption_before_the_picture_is_used_but_not_stolen():
    url = f"/media/{SERVICE_JOB}/picture_{{}}.png"
    job = job_of([page(0, [
        el("Caption", "Figure A: before"), el("Picture", image_url=url.format(0)),
        el("Picture", image_url=url.format(1)), el("Caption", "Figure B: after"),
        el("Picture", image_url=url.format(2)),
    ])], name="captions.pdf")
    crops = {url.format(n): picture_png(50, 40, seed=n) for n in range(3)}
    _, manifest = unpack(export(Fixture("c", "c", job, crops=crops), "images")[0])
    assert [e["caption"] for e in manifest["pictures"]] == ["Figure A: before", "Figure B: after", None]


def test_jpeg_is_named_jpg_and_kept_byte_for_byte():
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 100, 50)).save(buffer, "JPEG", quality=70)
    url = f"/media/{SERVICE_JOB}/picture_0.png"
    job = job_of([page(0, [el("Picture", image_url=url)])], name="photo.pdf")
    files, manifest = unpack(export(Fixture("j", "j", job, crops={url: buffer.getvalue()}), "images")[0])
    assert files["Extracted_Images/page_001_figure_001.jpg"] == buffer.getvalue()
    assert manifest["pictures"][0]["media_type"] == "image/jpeg"


def test_missing_and_unreadable_crops_are_listed_not_packed():
    url = f"/media/{SERVICE_JOB}/picture_{{}}.png"
    job = job_of([page(0, [el("Picture", image_url=url.format(n)) for n in range(3)])], name="p.pdf")
    crops = {url.format(0): picture_png(40, 30), url.format(1): b"not an image"}
    files, manifest = unpack(export(Fixture("m", "m", job, crops=crops), "images")[0])
    assert [n for n in files if n.startswith("Extracted_Images/")] == ["Extracted_Images/page_001_figure_001.png"]
    assert [e["available"] for e in manifest["pictures"]] == [True, False, False]
    assert manifest["pictures"][2]["file"] is None and manifest["pictures"][2]["sha256"] is None
    assert "page_001_figure_003 (image unavailable)" in files["descriptions.txt"].decode()
    with pytest.raises(ExportUnavailable):
        export(Fixture("none", "none", job, crops={url.format(1): b"junk"}), "images")


def test_needed_crops_cover_the_formats_that_embed_pictures():
    job = FIXTURES["T23"].job
    urls = list(FIXTURES["T23"].crops)
    for fmt in ("images", "html", "tex", "docx"):
        assert needed_crops(job, fmt) == urls
    assert needed_crops(job, "json") == []


def test_json_names_match_the_pictures_export():
    files, manifest = unpack(export(FIXTURES["T23"], "images")[0])
    doc = json.loads(export(FIXTURES["T23"], "json")[0])
    named = [e["image"] for p in doc["result"]["pages"] for e in p["elements"] if e["type"] == "Picture"]
    assert named == [e["file"] for e in manifest["pictures"]]
