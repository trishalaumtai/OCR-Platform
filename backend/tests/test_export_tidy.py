"""Findings 2.3, 2.6 and 3.5: small text clean-ups in the written exports. Made-up text only."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.services.exports.common import tidy_for_export
from tests.test_exports import el, export, job_of, page, png


def _tidy(*elements: dict) -> list[dict]:
    return tidy_for_export({"pages": [page(0, list(elements))]})["pages"][0]["elements"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Pada abad ke- 18 dan ke- 19.", "Pada abad ke-18 dan ke-19."),
        ("kanak- kanak bermain", "kanak-kanak bermain"),
        ("pre- and post-war", "pre- and post-war"),  # an open hyphen stays
        ("pra- dan pasca-merdeka", "pra- dan pasca-merdeka"),
        ("x - y", "x - y"),
        ("Lihat http://contoh.blogspot.com/2012/04/ telepuk.html untuk gambar.",
         "Lihat http://contoh.blogspot.com/2012/04/telepuk.html untuk gambar."),
        ("rujuk contoh.my/a/ b/c.html.", "rujuk contoh.my/a/b/c.html."),
        ("see www.example.com/ for details", "see www.example.com/ for details"),  # a word, not a path
    ],
)
def test_line_joins(text, expected):
    assert _tidy(el("Text", text))[0]["text"] == expected


def test_fullwidth_punctuation_in_a_latin_document():
    out = _tidy(el("Text", "【Company No.: 201001034084 (918007-M)】，ok"), el("Table", "\\begin{tabular}{l}Ａ１ \\\\\\end{tabular}"))
    assert out[0]["text"] == "[Company No.: 201001034084 (918007-M)], ok"
    assert "A1" in out[1]["text"]


def test_fullwidth_punctuation_kept_with_cjk_text():
    out = _tidy(el("Text", "【公司】，好"), el("Text", "【Note】"))
    assert out[0]["text"] == "【公司】，好" and out[1]["text"] == "【Note】"


def test_formulas_and_tables_keep_their_text():
    formula = "\\frac{a- b}{c}"
    table = "\\begin{tabular}{l}ke- 18 \\\\\\end{tabular}"
    out = _tidy(el("Formula", formula), el("Table", table))
    assert out[0]["text"] == formula and out[1]["text"] == table


def test_icons_and_symbol_only_picture_text_are_left_out():
    icon = el("Picture", "?", bbox=(0.1, 0.1, 0.12, 0.14), image_url="/media/j/picture_0.png")
    logo = el("Picture", "ACME", bbox=(0.1, 0.1, 0.26, 0.137), image_url="/media/j/picture_1.png")
    chart = el("Picture", "• ?", bbox=(0.1, 0.3, 0.6, 0.6), image_url="/media/j/picture_2.png")
    out = _tidy(icon, logo, chart)
    assert [e["text"] for e in out] == ["ACME", ""]  # the icon is gone; the chart keeps its image


def test_exports_use_the_tidy_text_and_skip_icons():
    icon_url, chart_url = "/media/svc-job-secret/picture_0.png", "/media/svc-job-secret/picture_1.png"
    job = job_of([page(0, [
        el("Text", "Pada abad ke- 18 【Nota】"),
        el("Picture", "?", bbox=(0.1, 0.1, 0.12, 0.14), image_url=icon_url),
        el("Picture", "", bbox=(0.1, 0.3, 0.6, 0.6), image_url=chart_url),
    ])])
    text = export(job, "txt")[0].decode("utf-8")
    assert "ke-18 [Nota]" in text and "?" not in text
    data, _ = export(job, "images", crops={icon_url: png(), chart_url: png()})
    names = [n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.endswith(".png")]
    assert len(names) == 1
