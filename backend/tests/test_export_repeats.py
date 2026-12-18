"""Finding 2.1: running headers, footers and logos repeated on every page are written once in the
exports (an option, on by default). Made-up documents only."""

from __future__ import annotations

import io
import zipfile

from app.services.exports.common import drop_repeated, repeated_elements
from tests.test_export_api import done, error_of, export as api_export
from tests.test_exports import el, export, job_of, page, png

LOGO = "/media/svc-job-secret/picture_{}.png"


def report_page(number: int) -> dict:
    return page(number, [
        el("Picture", "", bbox=(0.05, 0.02, 0.21, 0.057), image_url=LOGO.format(number)),
        el("Title", "SAMPLE TRADING BERHAD", bbox=(0.3, 0.02, 0.7, 0.05)),
        el("Text", f"Body text of page {number + 1}.", bbox=(0.1, 0.3, 0.9, 0.5)),
        el("Text", f"{108 + number} KPM", bbox=(0.4, 0.95, 0.6, 0.98), raw_type="page-footer"),
    ])


def test_furniture_repeated_on_later_pages_is_found_once_kept():
    result = {"pages": [report_page(n) for n in range(4)]}
    repeats = repeated_elements(result)
    # Pages 2-4 lose the logo, the running title and the page-number footer; page 1 keeps them.
    assert repeats == {(p, i) for p in (1, 2, 3) for i in (0, 1, 3)}
    kept = drop_repeated(result)
    assert [e["text"] for e in kept["pages"][1]["elements"]] == ["Body text of page 2."]
    assert len(kept["pages"][0]["elements"]) == 4


def test_body_text_and_single_pages_are_never_dropped():
    same_body = {"pages": [page(n, [el("Text", "Same sentence.", bbox=(0.1, 0.4, 0.9, 0.5))]) for n in range(3)]}
    assert repeated_elements(same_body) == set()  # in the middle of the page: content, not furniture
    one = {"pages": [report_page(0)]}
    assert repeated_elements(one) == set()
    # A logo in the middle of the page counts only on three or more pages.
    mid_logo = {"pages": [page(n, [el("Picture", "", bbox=(0.4, 0.4, 0.6, 0.5))]) for n in range(2)]}
    assert repeated_elements(mid_logo) == set()


def test_exports_write_furniture_once_unless_kept():
    job = job_of([report_page(n) for n in range(3)])
    text = export(job, "txt")[0].decode("utf-8")
    assert text.count("SAMPLE TRADING BERHAD") == 1 and text.count("KPM") == 1
    assert all(f"Body text of page {n}." in text for n in (1, 2, 3))

    from app.services.exports import ExportSource, write_export

    out = io.BytesIO()
    write_export(ExportSource(job=job, repeats="keep"), "txt", out)
    assert out.getvalue().decode("utf-8").count("SAMPLE TRADING BERHAD") == 3

    crops = {LOGO.format(n): png() for n in range(3)}
    data, _ = export(job, "images", crops=crops)
    pictures = [n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.endswith(".png")]
    assert len(pictures) == 1  # the logo once


def test_json_export_keeps_every_page_as_read():
    job = job_of([report_page(n) for n in range(3)])
    from app.services.exports import ExportSource, write_export

    kept, left_out = io.BytesIO(), io.BytesIO()
    write_export(ExportSource(job=job, repeats="keep"), "json", kept)
    write_export(ExportSource(job=job, repeats="leave_out"), "json", left_out)
    strip = lambda b: b"\n".join(line for line in b.splitlines() if b"exported_at" not in line)  # noqa: E731
    assert strip(kept.getvalue()) == strip(left_out.getvalue())


def test_route_accepts_the_option(client):
    job = done(client)
    assert api_export(client, job["job_id"], "txt", repeats="keep").status_code == 200
    assert api_export(client, job["job_id"], "txt", repeats="leave_out").status_code == 200
    assert error_of(api_export(client, job["job_id"], "txt", repeats="sometimes"))[0] == 422


def test_numbered_headings_and_large_pictures_are_content():
    headings = {"pages": [page(n, [el("Section-header", f"Part {n + 1}", bbox=(0.1, 0.03, 0.5, 0.06))])
                          for n in range(4)]}
    assert repeated_elements(headings) == set()  # "Part 1" is not "Part 2"
    photos = {"pages": [page(n, [el("Picture", "", bbox=(0.1, 0.0, 0.9, 0.2))]) for n in range(3)]}
    assert repeated_elements(photos) == set()  # a photo laid out the same way on each page


def test_figure_names_stay_put_when_a_logo_is_left_out():
    chart = "/media/svc-job-secret/chart_{}.png"
    pages = [page(n, report_page(n)["elements"][:1] + [
        el("Picture", "", bbox=(0.1, 0.3, 0.7, 0.7), image_url=chart.format(n))]) for n in range(2)]
    job = job_of(pages)
    crops = {**{LOGO.format(n): png() for n in range(2)}, **{chart.format(n): png() for n in range(2)}}
    data, _ = export(job, "images", crops=crops)
    names = sorted(n.rsplit("/", 1)[-1] for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.endswith(".png"))
    # Page 2's chart is its second picture: still figure 2, as in the JSON export.
    assert names == ["page_001_figure_001.png", "page_001_figure_002.png", "page_002_figure_002.png"]
    import json

    pages_out = json.loads(export(job, "json")[0])["result"]["pages"]
    chart_on_page_2 = pages_out[1]["elements"][1]["image"]
    assert chart_on_page_2.endswith("page_002_figure_002.png")  # the same name in the JSON export
