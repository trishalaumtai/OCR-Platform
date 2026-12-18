"""Markdown (.md / .zip) over the T01–T24 fixtures, checked by *rendering* it with a CommonMark
parser (markdown-it-py, tables on, raw HTML on so an escaping mistake would show up as a tag):
headings, tables (cells and merged cells), lists, formulas, images inside the ZIP, and safety."""

from __future__ import annotations

import io
import re
import time
import zipfile
from html.parser import HTMLParser

import pytest

from app.services.exports import ExportUnavailable, availability

from .fixtures import FORMULAS, MERGED_ROWS, PRIVATE, SERVICE_JOB, Fixture, all_fixtures, el, job_of, page
from .harness import export

markdown_it = pytest.importorskip("markdown_it")  # test-only dependency

FIXTURES = {f.id: f for f in all_fixtures()}
WITH_CONTENT = [fid for fid in FIXTURES if fid != "T21"]
KEY_INFO_HEADINGS = {"Key information", "Line items", "Form fields", "Checkboxes"}


def md_of(f: Fixture, *, crops=True, language="en") -> tuple[str, dict[str, bytes], object]:
    """(Markdown text, other files in the ZIP, ExportInfo)."""
    if not crops:
        f = Fixture(f.id, f.title, f.job)
    data, info = export(f, "md", language=language)
    if data[:2] != b"PK":
        assert info.media_type == "text/markdown; charset=utf-8" and info.filename.endswith("-ocr.md")
        return data.decode("utf-8"), {}, info
    assert info.media_type == "application/zip" and info.filename.endswith("-ocr-md.zip")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        mds = [n for n in names if n.endswith(".md")]
        assert len(mds) == 1 and "/" not in mds[0]
        files = {n: archive.read(n) for n in names if n != mds[0]}
        return archive.read(mds[0]).decode("utf-8"), files, info


def render(text: str) -> str:
    return markdown_it.MarkdownIt("commonmark", {"html": True}).enable("table").render(text)


class Page(HTMLParser):
    """What a reader sees: tags with attributes, headings, tables (merged cells expanded), text."""

    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.headings: list[tuple[int, str]] = []
        self.tables: list[list[list[str]]] = []
        self.lists: list[list[str]] = []
        self.text: list[str] = []
        self._heading = None
        self._rows = None
        self._cell = None
        self._items = None
        self._number = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if re.fullmatch(r"h[1-6]", tag):
            self._heading = [int(tag[1]), ""]
        elif tag == "table":
            self._rows = []
        elif tag == "tr":
            self._rows.append([])
        elif tag in ("td", "th"):
            self._cell = ["", int(attrs.get("colspan", 1)), int(attrs.get("rowspan", 1))]
        elif tag in ("ul", "ol"):
            self._items = []
            self._number = int(attrs.get("start") or 1) if tag == "ol" else None
        elif tag == "li" and self._items is not None:
            self._items.append("")
            if self._number is not None:  # a reader sees the number of an ordered item
                self.text.append(f"{self._number}. ")
                self._number += 1

    def handle_endtag(self, tag):
        if re.fullmatch(r"h[1-6]", tag) and self._heading:
            self.headings.append((self._heading[0], self._heading[1].strip()))
            self._heading = None
        elif tag in ("td", "th"):
            self._rows[-1].append(tuple(self._cell))
            self._cell = None
        elif tag == "table":
            self.tables.append(_expand(self._rows))
            self._rows = None
        elif tag in ("ul", "ol"):
            self.lists.append([item.strip() for item in self._items])
            self._items = None

    def handle_data(self, data):
        self.text.append(data)
        if self._heading:
            self._heading[1] += data
        if self._cell is not None:
            self._cell[0] += data
        elif self._items:
            self._items[-1] += data


def _expand(rows) -> list[list[str]]:
    """HTML rows with colspan/rowspan -> a grid with the text in each merged area's top-left cell."""
    grid: dict[tuple[int, int], str] = {}
    for r, row in enumerate(rows):
        c = 0
        for text, colspan, rowspan in row:
            while (r, c) in grid:
                c += 1
            for dr in range(rowspan):
                for dc in range(colspan):
                    grid[(r + dr, c + dc)] = text.strip() if (dr, dc) == (0, 0) else ""
            c += colspan
    width = max(c for _r, c in grid) + 1
    return [[grid.get((r, c), "") for c in range(width)] for r in range(len(rows))]


def assert_safe(html: str, files: dict[str, bytes]) -> None:
    allowed = {"h1", "h2", "h3", "p", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "em",
               "strong", "br", "hr", "blockquote", "code", "pre", "img"}
    for tag, attrs in Page(html).tags:
        assert tag in allowed, f"unexpected <{tag}> in the rendered Markdown"
        assert not [a for a in attrs if a.startswith("on")], f"event handler on <{tag}>"
        assert not [v for v in attrs.values() if v and "javascript:" in v.lower()]
        if tag == "img":
            assert attrs["src"].startswith("images/") and attrs["src"] in files, attrs["src"]
        if tag in ("th", "td"):
            assert set(attrs) <= {"colspan", "rowspan", "style"}


# ── Every fixture ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("fid", WITH_CONTENT)
def test_renders_safely_with_the_content(fid):
    f = FIXTURES[fid]
    text, files, _ = md_of(f)
    html = render(text)
    assert_safe(html, files)
    seen = re.sub(r"\s+", " ", "".join(Page(html).text))
    missing = [t for t in f.text if re.sub(r"\s+", " ", t) not in seen]
    assert not missing, f"lost in the rendered page: {missing}"
    assert not [t for t in f.absent if t in text]
    assert not [p for p in PRIVATE if p in text] and "/media/" not in text and SERVICE_JOB not in text
    assert "\n\n\n" not in text and text.endswith("\n") and not text.endswith("\n\n")


@pytest.mark.parametrize("fid", [fid for fid, f in FIXTURES.items() if f.headings])
def test_heading_hierarchy(fid):
    f = FIXTURES[fid]
    headings = Page(render(md_of(f)[0])).headings
    document = [(level, h) for level, h in headings if h not in KEY_INFO_HEADINGS]
    assert [h for _level, h in document] == f.headings
    levels = [level for level, _h in document]
    assert levels[0] == 1, "the document's first heading is a level-1 heading"
    assert all(b <= a + 1 for a, b in zip(levels, levels[1:])), f"skipped level: {levels}"


def test_title_is_h1_and_sections_h2():
    headings = Page(render(md_of(FIXTURES["T02"])[0])).headings
    assert headings[0] == (1, "Annual Survey Report 2025") and {lvl for lvl, _ in headings[1:]} == {2}
    # No Title in the document: its Section-headers are the top level (no h2 without an h1).
    assert Page(render(md_of(FIXTURES["T11"])[0])).headings == [(1, "Leave application process")]


@pytest.mark.parametrize("fid", [fid for fid, f in FIXTURES.items() if f.tables and f.check_tables])
def test_tables_render_with_every_cell(fid):
    f = FIXTURES[fid]
    tables = Page(render(md_of(f)[0])).tables
    tables = [t for t in tables if t[0][:2] != ["Field", "Value"] or fid == "T24"]  # key-information tables
    if fid in ("T13", "T14"):  # also have key-information / line-item tables before the document
        tables = tables[-len(f.tables):]
    assert tables == ([MERGED_FLAT] if fid == "T05" else f.tables)  # merged headers flattened


MERGED_FLAT = [  # MERGED_ROWS as one header row: spanning headers repeated, stacked ones joined
    ["Region", "Sales (units) 2024", "Sales (units) 2025", "Revenue (RM) 2024", "Revenue (RM) 2025"],
    *MERGED_ROWS[2:],
]


def test_merged_cells_become_a_plain_pipe_table():
    # Many Markdown viewers do not show raw HTML, so a merged-cell table is a pipe table too.
    text = md_of(FIXTURES["T05"])[0]
    assert "<table" not in text and "```" not in text
    assert "| Region | Sales (units) 2024 | Sales (units) 2025 | Revenue (RM) 2024 | Revenue (RM) 2025 |" in text
    assert "| Total |   |   | 152,600.00 | 171,500.00 |" in text  # merged data cell: text in its first cell
    assert Page(render(text)).tables == [MERGED_FLAT]
    latex = r"\begin{tabular}{ll}\multicolumn{2}{c}{<script>x</script> A \& B} \\ <img onerror=y> & z \\ \end{tabular}"
    text = md_of(Fixture("X", "x", job_of([page(0, [el("Table", latex)])], name="t.pdf")))[0]
    assert "\\<script\\>" in text and "\\<img onerror=y\\>" in text  # escaped: never live HTML
    html = render(text)
    assert_safe(html, {})
    assert Page(html).tables == [[["<script>x</script> A & B", "<script>x</script> A & B"], ["<img onerror=y>", "z"]]]


def test_large_document():
    f = FIXTURES["T22"]
    started = time.perf_counter()
    data, _ = export(f, "md")
    elapsed = time.perf_counter() - started
    print(f"\n[measure] md, T22 (50 pages): {elapsed * 1000:.1f} ms, {len(data) / 1024:.1f} KiB")
    page_ = Page(render(data.decode("utf-8")))
    assert len(page_.tables) == 10 and len(page_.headings) == 50
    assert data.decode().count("\n---\n") == 49
    assert elapsed < 2


# ── Structure ───────────────────────────────────────────────────────────────


def test_paragraphs_lists_and_line_breaks():
    job = job_of([page(0, [
        el("Text", "No. 12, Jalan Melati 3\n43000 Kajang\n\n\nSelangor"),
        el("Text", "• Bulleted item", raw_type="list-item"),
        el("Text", "Plain item", raw_type="list-item"),
        el("Text", "After the list."),
        el("Text", "1. First step", raw_type="list-item"),
        el("Text", "2. Second step", raw_type="list-item"),
    ])], name="p.pdf")
    text = md_of(Fixture("P", "p", job))[0]
    assert "No. 12, Jalan Melati 3\\\n43000 Kajang\n\nSelangor" in text  # hard break, then a new paragraph
    assert "- Bulleted item\n- Plain item\n\nAfter the list." in text
    assert "1. First step\n2. Second step" in text
    rendered = Page(render(text))
    assert rendered.lists == [["Bulleted item", "Plain item"], ["First step", "Second step"]]
    assert "<br" in render(text)


def test_bold_and_italic_from_the_ocr_markup():
    job = job_of([page(0, [
        el("Text", "**TAX INVOICE** issued to _Syarikat Contoh_ and <b>paid</b> in <i>full</i>."),
        el("Text", "An unclosed <b>tag and a lone * star and snake_case_name stay literal."),
        el("Text", "Total: **RM 45.00**", raw_type="list-item"),
    ])], name="b.pdf")
    html = render(md_of(Fixture("B", "b", job))[0])
    assert "<strong>TAX INVOICE</strong>" in html and "<em>Syarikat Contoh</em>" in html
    assert "<strong>paid</strong>" in html and "<em>full</em>" in html
    assert "An unclosed tag and a lone * star and snake_case_name stay literal." in html
    assert "<li>Total: <strong>RM 45.00</strong></li>" in html


def test_formulas_keep_their_latex():
    text = md_of(FIXTURES["T08"])[0]
    assert "$x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}$" in text  # \( \) -> inline maths
    assert "$$\n\\int_0^1 x^2\\,dx=\\frac{1}{3}\n$$" in text  # \[ \] -> display maths
    assert "$$\nA=\\begin{pmatrix}1 & 2\\\\ 3 & 4\\end{pmatrix}\n$$" in text
    assert "$e^{i\\pi}+1=0$" in text
    for formula in FORMULAS:
        assert re.sub(r"^\\[(\[]|\\[)\]]$", "", formula) in text
    job = job_of([page(0, [el("Formula", r"\[a<b \text{ costs } $5 [x](javascript:y)\]")])], name="f.pdf")
    risky = md_of(Fixture("F", "f", job))[0]
    # Outside the LaTeX export's allow-list (a bare $ in \\text): shown as its exact source, not maths.
    assert risky == "```latex\na<b \\text{ costs } $5 [x](javascript:y)\n```\n"
    assert "<a" not in render(risky)


def test_unreadable_table_is_a_fenced_block_that_cannot_be_escaped():
    latex = r"\begin{tabular}{l}\begin{minipage}```" + "\n<script>x</script>```\\end{minipage}\\end{tabular}"
    text = md_of(Fixture("U", "u", job_of([page(0, [el("Table", latex)])], name="u.pdf")))[0]
    assert text.startswith("````latex\n") and latex in text
    html = render(text)
    assert "<script>" not in html and "&lt;script&gt;" in html


# ── Pictures ────────────────────────────────────────────────────────────────


def test_pictures_go_in_a_zip_with_relative_links():
    f = FIXTURES["T23"]
    text, files, info = md_of(f)
    assert info.filename == "site-visit-photos-ocr-md.zip"
    assert sorted(files) == [f"images/page_001_figure_{n:03d}.png" for n in range(1, 5)] + [
        f"images/page_002_figure_{n:03d}.png" for n in range(1, 5)]
    assert set(files.values()) == set(f.crops.values())  # the crops as they are
    links = re.findall(r"!\[([^\]]*)\]\(([^)]*)\)", text)
    assert [path for _alt, path in links] == sorted(files)
    assert links[0][0] == "Photo 1: site visit, area A"  # alt = the document's caption
    html = render(text)
    assert_safe(html, files)
    assert html.count("<img") == 8


def test_picture_alt_falls_back_to_the_description():
    text, files, _ = md_of(FIXTURES["T11"])  # no caption next to the flowchart
    assert "![A flowchart: submit, supervisor review, HR approval, done.](images/page_001_figure_001.png)" in text
    assert "> **Image description (generated):** A flowchart" in text
    assert list(files) == ["images/page_001_figure_001.png"]


def test_without_crops_a_plain_markdown_file():
    text, files, info = md_of(FIXTURES["T09"], crops=False)
    assert files == {} and info.filename == "science-textbook-ch3-ocr.md"
    assert "![" not in text and "> **Image description (generated):** A diagram showing" in text
    no_description = md_of(FIXTURES["T10"], crops=False)[0]
    assert "> **Image (no description available)**" in no_description


def test_missing_crop_keeps_the_description_only():
    f = FIXTURES["T09"]
    job = job_of([page(0, [el("Picture", "", image_url=f"/media/{SERVICE_JOB}/picture_9.png",
                              description="Unavailable picture."),
                           *f.job["result"]["pages"][0]["elements"]])], name="m.pdf")
    text, files, _ = md_of(Fixture("M", "m", job, crops=f.crops))
    assert list(files) == ["images/page_001_figure_002.png"]  # numbered by position on the page
    assert "> **Image description (generated):** Unavailable picture." in text


# ── Safety ──────────────────────────────────────────────────────────────────


def test_injection_is_inert():
    text, files, _ = md_of(FIXTURES["T24"])
    html = render(text)
    assert_safe(html, files)
    for raw in ("<script>", "<img", "<a ", "javascript:alert(3)\">", "<a href"):
        assert raw not in html
    seen = "".join(Page(html).text)
    for shown in ("<script>alert('title')</script> Security test", "<img src=x onerror=alert(1)>",
                  "[click](javascript:alert(3))", "![x](http://evil.example/t.png)", "% $ # _ { } ~ ^"):
        assert shown in seen, shown  # shown as text, exactly as the OCR read it
    assert Page(html).tables[0] == FIXTURES["T24"].tables[0]


@pytest.mark.parametrize("line", ["# not a heading", "- not a list", "+ not a list", "> not a quote", "===",
                                  "---", "    not code", "```not a fence", "| not | a table |", "<div>x</div>",
                                  "&lt;entity&gt;", "2 * 3 * 4 = 24", "[x]: http://ref.example", "~~not struck~~"])
def test_markdown_syntax_in_ocr_text_is_literal(line):
    job = job_of([page(0, [el("Text", "Paragraph before."), el("Text", line)])], name="s.pdf")
    html = render(md_of(Fixture("S", "s", job))[0])
    assert html.count("<p>") == 2 and not re.search(r"<(h\d|ul|blockquote|pre|code|table|div|hr|em|del|s)\b", html)
    assert line.strip() in "".join(Page(html).text)


def test_corrections_are_used():
    text = md_of(FIXTURES["T20"])[0]
    assert text.startswith("# Meeting Minutes\n\nAttendees: Aisha, Ben, Chong\n\n")
    assert "| Book venue | Chong |" in text and "Minuts" not in text


def test_labels_follow_the_language():
    text = md_of(FIXTURES["T09"], crops=False, language="ms")[0]
    assert "> **Huraian imej (dijana):** A diagram" in text


def test_empty_document_is_refused():
    assert availability(FIXTURES["T21"].job, original_available=False)["md"] == "no_text"
    with pytest.raises(ExportUnavailable):
        export(FIXTURES["T21"], "md")
