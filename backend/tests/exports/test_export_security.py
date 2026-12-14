"""T24 (the security document) through HTML, LaTeX, JSON, pictures and Markdown: hostile OCR text is
data, never markup, commands, links or paths."""

from __future__ import annotations

import copy
import io
import json
import re
import zipfile
from html.parser import HTMLParser

import pytest

from app.services.exports import FORMATS, export_filename

from .fixtures import SERVICE_JOB, Fixture, fixture, picture_png
from .harness import export, html_text
from .test_latex_export import DANGEROUS, strip_comments, tex_files, validate_latex

T24 = fixture("T24")
HOSTILE = "<script>alert('pic')</script><img src=x onerror=alert(9)> \\input{/etc/passwd} ../../x"


def with_picture() -> Fixture:
    """T24 plus a picture whose description, caption and inner text are hostile too."""
    job = copy.deepcopy(T24.job)
    url = f"/media/{SERVICE_JOB}/picture_0.png"
    elements = job["result"]["pages"][0]["elements"]
    elements.append({**copy.deepcopy(elements[1]), "type": "Picture", "text": HOSTILE, "description": HOSTILE,
                     "image_url": url})
    elements.append({**copy.deepcopy(elements[1]), "type": "Caption", "text": "Figure: " + HOSTILE})
    return Fixture("T24p", "T24 with a picture", job, crops={url: picture_png(80, 60)})


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, list]] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))


@pytest.mark.parametrize("doc", [T24, with_picture()], ids=["T24", "T24-picture"])
def test_html_is_inert(doc):
    html = export(doc, "html")[0].decode("utf-8")
    assert "<script" not in html.lower() and "<img src=x" not in html
    parser = _Tags()
    parser.feed(html)
    assert {t for t, _ in parser.tags} & {"script", "iframe", "object", "embed", "link", "base", "form", "a"} <= {"a"}
    for tag, attrs in parser.tags:
        for name, value in attrs:
            assert not name.lower().startswith("on"), (tag, name)
            assert "javascript:" not in (value or "").lower(), (tag, name)
            if name in ("src", "href"):
                assert value.startswith(("data:image/", "#")), value[:40]
    text = html_text(html)
    assert "<script>alert('title')</script> Security test" in text  # shown as text
    assert '<a href="javascript:alert(2)">link</a>' in text
    assert "=HYPERLINK(\"http://evil.example\",\"click\")" in text


@pytest.mark.parametrize("doc", [T24, with_picture()], ids=["T24", "T24-picture"])
def test_latex_has_no_dangerous_commands(doc):
    data = export(doc, "tex")[0]
    source = validate_latex(data)  # structure, allow-listed commands, images present
    body = strip_comments(source.split("\\begin{document}", 1)[1])
    assert not DANGEROUS.search(body)
    for word in ("input", "include", "write18", "openout", "immediate", "href", "url", "catcode", "def"):
        assert not re.search(rf"\\{word}(?![A-Za-z])", body), word
    assert "\\textbackslash{}input\\{/etc/passwd\\}" in body  # neutralised, still readable
    assert "\\textbackslash{}href" in body  # the formula fell back to escaped text
    assert "^^" not in source and source.count("\\end{document}") == 1
    _, files = tex_files(data)
    assert all(re.fullmatch(r"images/page_\d{3}_figure_\d{3}\.(png|jpg)", n) for n in files)


def test_json_keeps_hostile_text_as_data():
    data = export(with_picture(), "json")[0]
    doc = json.loads(data)
    elements = doc["result"]["pages"][0]["elements"]
    assert elements[0]["text"] == "<script>alert('title')</script> Security test"
    assert elements[-2]["image"] == "page_001_figure_001.png" and elements[-2]["description"] == HOSTILE
    assert doc["document"] == "../../etc/passwd <script>.pdf"  # a value, never used as a path


def test_pictures_zip_names_are_ours():
    data = export(with_picture(), "images")[0]
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
    assert names == ["Extracted_Images/page_001_figure_001.png", "manifest.json", "descriptions.txt"]
    assert manifest["pictures"][0]["caption"] == "Figure: " + HOSTILE  # data inside JSON, not a name


ZIP_CASES = [("images", with_picture()), ("tex", with_picture()), ("md", with_picture())]


@pytest.mark.parametrize("fmt, doc", ZIP_CASES, ids=[c[0] for c in ZIP_CASES])
def test_zip_entries_are_relative_and_safe(fmt, doc):
    data, _ = export(doc, fmt)
    if data[:2] != b"PK":
        pytest.skip(f"{fmt} is not a ZIP here")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            assert not name.startswith(("/", "\\")) and not re.match(r"^[A-Za-z]:", name), name
            assert ".." not in name.replace("\\", "/").split("/"), name
            assert "\\" not in name and "\x00" not in name and "<" not in name, name


@pytest.mark.parametrize("fmt", FORMATS)
def test_filenames_are_safe(fmt):
    name = export_filename(T24.job, fmt)
    assert "/" not in name and "\\" not in name and ".." not in name, name
    assert not re.search(r'[<>:"|?*\x00-\x1f]', name), name
    assert name.startswith("_etc_passwd _script_-ocr")


def test_markdown_does_not_create_live_html_or_links():
    md = export(T24, "md")[0].decode("utf-8")
    # CommonMark: "\<" is a literal "<", never the start of an HTML tag.
    assert not re.search(r"(?<!\\)<(script|img|a\b|iframe)", md, re.IGNORECASE)
    assert not re.search(r"(?<!\\)\]\(javascript:", md)


def test_markdown_formula_is_not_passed_through_with_dangerous_commands():
    md = export(T24, "md")[0].decode("utf-8")
    assert "$\\input{secret}\\href" not in md
    assert "```latex\n\\input{secret}\\href{http://evil.example}{x}" in md  # shown as source, not maths
