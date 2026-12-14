"""HTML export over the T01–T24 fixtures: a self-contained, inert, semantic report page.

No browser is run here (no visual rendering): the structure, the style sheet's rules and the
attributes are checked."""

from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest

from app.services.exports import availability
from app.services.exports.html import CSP

from .fixtures import Fixture, all_fixtures, el, job_of, page
from .harness import export, html_text, squash

FIXTURES = {f.id: f for f in all_fixtures()}
CASES = [fid for fid, f in FIXTURES.items() if availability(f.job, original_available=False)["html"] is None]


class Tree(HTMLParser):
    """Start tags with attributes, plus an open-element stack check (void elements excepted)."""

    VOID = {"meta", "img", "br", "link", "hr", "input", "source", "col", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.data: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes {self.stack[-1:] or 'nothing'}")
        else:
            self.stack.pop()

    def handle_data(self, data):
        self.data.append(data)


def parse(data: bytes) -> tuple[str, Tree]:
    html = data.decode("utf-8")
    tree = Tree()
    tree.feed(html)
    tree.close()
    return html, tree


def names(tree: Tree, tag: str) -> list[dict]:
    return [a for t, a in tree.tags if t == tag]


@pytest.mark.parametrize("fid", CASES)
def test_every_fixture_is_a_valid_inert_report(fid):
    fixture = FIXTURES[fid]
    data, info = export(fixture, "html")
    html, tree = parse(data)
    assert info.media_type == "text/html; charset=utf-8" and info.filename.endswith("-ocr.html")
    assert html.startswith("<!DOCTYPE html>\n") and not tree.errors and not tree.stack, tree.errors
    # Inert and self-contained.
    assert [a["content"] for a in names(tree, "meta") if a.get("http-equiv")] == [CSP]
    assert "<script" not in html.lower() and "<link" not in html.lower() and "<iframe" not in html.lower()
    for tag, attrs in tree.tags:
        for name, value in attrs.items():
            assert not name.startswith("on"), (tag, name)
            if name in ("src", "href", "action", "srcset", "poster"):
                assert value.startswith(("data:image/", "#")), (tag, name, value[:40])
    assert "url(" not in html.split("</style>")[0].split("<style>")[1]  # no external CSS resources
    # Headings: one h1 first, levels never skip.
    levels = [int(t[1]) for t, _ in tree.tags if re.fullmatch(r"h[1-6]", t)]
    assert levels[0] == 1 and names(tree, "h1")[0].get("id") == "document-title"
    for before, after in zip(levels, levels[1:]):
        assert after <= before + 1, levels
    # Content.
    text = squash(html_text(html))
    missing = [t for t in fixture.text if squash(t) not in text]
    assert not missing, missing
    for heading in fixture.headings:
        assert squash(heading) in text
    for leaked in fixture.absent:
        assert leaked not in text
    # Tables: caption, header scopes, wrapped for horizontal scrolling.
    assert len(names(tree, "caption")) == len(names(tree, "table"))
    for th in names(tree, "th"):
        assert th.get("scope") in ("col", "colgroup", "row")
    wraps = [a for a in names(tree, "div") if a.get("class") == "table-wrap"]
    assert len(wraps) == len(names(tree, "table"))
    # Pictures: embedded, sized, with alt text.
    imgs = names(tree, "img")
    assert len(imgs) == fixture.pictures
    for img in imgs:
        assert img["src"].startswith("data:image/png;base64,") and img["alt"]
        assert int(img["width"]) > 0 and int(img["height"]) > 0


def test_style_sheet_layout_and_print_rules():
    html = export(FIXTURES["T03"], "html")[0].decode()
    css = html.split("<style>")[1].split("</style>")[0]
    assert "max-width: 860px" in css and "@media (max-width: 640px)" in css
    assert "background: #FFFFFF" in css
    assert "figure img { display: block; max-width: 100%; height: auto;" in css
    assert ".table-wrap { overflow-x: auto;" in css
    printing = css.split("@media print")[1]
    for rule in ("@page", "thead { display: table-header-group; }", "break-inside: avoid", ".table-wrap { overflow: visible;"):
        assert rule in printing, rule


def test_presets_change_presentation_only():
    pages = {style: export(FIXTURES["T05"], "html", style=style)[0].decode() for style in ("professional", "minimal", "original")}
    pro = pages["professional"].split("</style>")[0]
    assert "--heading: #243B53" in pro and "--accent: #0F766E" in pro and "--head-bg: #243B53" in pro
    assert "--band" not in pro and "background: #F5F7FA" in pro  # banded rows
    minimal = pages["minimal"].split("</style>")[0]
    assert "#243B53" not in minimal and "--head-bg: transparent" in minimal and "#F5F7FA" not in minimal
    bodies = {style: page.split("</style>")[1] for style, page in pages.items()}
    assert bodies["professional"] == bodies["minimal"] == bodies["original"]


def test_merged_cells_numbers_and_totals():
    html, tree = parse(export(FIXTURES["T05"], "html")[0])
    assert '<th scope="col" rowspan="2">Region</th>' in html
    assert '<th scope="colgroup" colspan="2">Sales (units)</th>' in html
    assert '<td class="num">94,500.00</td>' in html
    assert '<tr class="total"><td colspan="3">Total</td>' in html
    assert len(names(tree, "thead")) == 1 and len(names(tree, "tbody")) == 1


def test_table_caption_comes_from_the_document():
    html, tree = parse(export(FIXTURES["T06"], "html")[0])
    captions = re.findall(r"<caption[^>]*>([^<]*)</caption>", html)
    assert captions == ["Table 1: Staff directory", "Table 2: Asset register", "Table 3: Budget versus actual"]
    assert '<td class="num">58,910</td>' in html and "<td>Aminah Yusof</td>" in html


def test_figures_keep_their_aspect_ratio_and_label_descriptions():
    html, tree = parse(export(FIXTURES["T10"], "html")[0])
    (img,) = names(tree, "img")
    assert (img["width"], img["height"]) == ("640", "900")
    assert "<figcaption>" in html and "Figure 1: Parts of a flowering plant" in html
    assert "generated" not in html.split("<figure>")[1]  # no description: none invented
    textbook, _ = parse(export(FIXTURES["T09"], "html")[0])
    assert ('<p class="generated"><span class="generated-label" lang="en">Image description (generated):</span> '
            "A diagram showing the sun heating the sea and vapour rising.</p>") in textbook


def test_the_crop_is_embedded_unchanged():
    import base64

    html, tree = parse(export(FIXTURES["T23"], "html")[0])
    embedded = [base64.b64decode(a["src"].split(",", 1)[1]) for a in names(tree, "img")]
    assert embedded == list(FIXTURES["T23"].crops.values())


def test_title_is_the_report_heading_and_file_name_is_metadata():
    html, tree = parse(export(FIXTURES["T01"], "html")[0])
    assert re.search(r'<h1 id="document-title">Hall Booking Confirmation</h1>', html)
    assert len(names(tree, "h1")) == 1
    assert "hall-booking-letter.pdf" in html_text(html) and "<title>Hall Booking Confirmation</title>" in html
    # Without a Title first, the file name is the heading.
    flow, _ = parse(export(FIXTURES["T11"], "html")[0])
    assert '<h1 id="document-title">leave-flowchart.pdf</h1>' in flow


def test_lists_and_sections():
    html, tree = parse(export(FIXTURES["T09"], "html")[0])
    assert "<ul>\n<li>Key terms</li>\n<li>evaporation</li>\n<li>condensation</li>\n</ul>" in html
    assert [a.get("class") for a in names(tree, "section")] == ["page"]


def test_quality_notes_and_low_confidence():
    html, _ = parse(export(FIXTURES["T19"], "html")[0])
    assert '<aside class="notice" aria-labelledby="processing-notes">' in html
    assert "the image is blurred" in html
    assert html.count('<span class="badge" lang="en">Low OCR confidence</span>') == 2
    malay = export(FIXTURES["T19"], "html", language="ms")[0].decode()
    assert "Keyakinan OCR rendah" in malay and "Nota pemprosesan" in malay


def test_corrections_are_applied_and_counted():
    html, _ = parse(export(FIXTURES["T20"], "html")[0])
    text = html_text(html)
    assert "Meeting Minutes" in text and "Minuts" not in text and "Atendees" not in text and "Chong" in text
    assert "3 correction(s) made during review are included" in text


def test_key_information_comes_first():
    html, tree = parse(export(FIXTURES["T13"], "html")[0])
    assert html.index('class="key-information"') < html.index('class="page"')
    assert "INV-2026-0107" in html


def test_unreadable_table_shows_its_source():
    job = job_of([page(0, [el("Table", r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}")])], name="x.pdf")
    html, _ = parse(export(Fixture("bad", "bad", job), "html")[0])
    assert "could not be read as a grid" in html and "<pre><code>" in html


def test_table_cells_break_between_words_only():
    """Found in a phone-width screenshot: with overflow-wrap:anywhere on cells, a wide ledger was
    squeezed to one letter per line instead of scrolling in its .table-wrap."""
    import re

    from .fixtures import fixture
    from .harness import export

    page = export(fixture("T07"), "html")[0].decode("utf-8")
    style = page[page.index("<style"):page.index("</style>")]
    for rule in re.findall(r"([^{}]+)\{([^}]*)\}", style):
        selectors = {s.strip() for s in rule[0].split(",")}
        if selectors & {"td", "th"}:
            assert "anywhere" not in rule[1], rule
    assert ".table-wrap" in style and "overflow-x: auto" in style


def test_key_information_numbers_are_right_aligned():
    from .fixtures import fixture
    from .harness import export

    page = export(fixture("T13"), "html")[0].decode("utf-8")
    items = page[page.index('id="line-items-caption"'):]
    items = items[:items.index("</table>")]
    assert '<td class="num">12.50</td>' in items and "<td>A4 Paper (ream)</td>" in items
    assert '<th scope="col" class="num">Amount</th>' in items
