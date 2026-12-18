"""Word export layout checks over the T01–T24 fixtures: the file is opened with python-docx and its
XML inspected (page set-up, styles, tables, sections, pictures, equations). There is no Word or
LibreOffice here, so nothing is rendered: these check structure, not appearance."""

from __future__ import annotations

import copy
import io
import time

import docx
import pytest
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image

from app.services.exports import style as ds
from app.services.exports.docx_export import is_number, latex_to_omml

from .fixtures import el, fixture, job_of, page
from .harness import docx_text, export, squash

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
A4_W, A4_H = 210 / 25.4, 297 / 25.4
TEXT_WIDTH = A4_W - 2 * ds.MARGIN_IN


def open_docx(fid_or_fixture, style="professional"):
    fx = fixture(fid_or_fixture) if isinstance(fid_or_fixture, str) else fid_or_fixture
    data, _ = export(fx, "docx", style=style)
    return docx.Document(io.BytesIO(data)), data


def with_elements(fid: str, before=(), after=()):
    fx = copy.deepcopy(fixture(fid))
    elements = fx.job["result"]["pages"][0]["elements"]
    elements[:0] = list(before)
    elements.extend(after)
    return fx


def header_cells(table, rows: int):
    return [tc for tr in table._tbl.tr_lst[:rows] for tc in tr.tc_lst]


def fill(tc) -> str | None:
    shd = tc.find(f"{W}tcPr/{W}shd")
    return None if shd is None else shd.get(f"{W}fill")


def body_order(doc):
    """("p"/"tbl"/"sect", element) in body order; "sect" marks a paragraph that ends a section."""
    out = []
    for child in doc.element.body:
        if child.tag == f"{W}tbl":
            out.append(("tbl", child))
        elif child.tag == f"{W}p":
            out.append(("sect" if child.find(f"{W}pPr/{W}sectPr") is not None else "p", child))
    return out


# ── Page set-up and styles ──────────────────────────────────────────────────


@pytest.mark.parametrize("style", ds.STYLES)
def test_a4_margins_and_page_numbers(style):
    doc, _ = open_docx("T01", style)
    section = doc.sections[0]
    assert section.orientation == WD_ORIENT.PORTRAIT
    assert section.page_width.inches == pytest.approx(A4_W, abs=0.01)
    assert section.page_height.inches == pytest.approx(A4_H, abs=0.01)
    for margin in (section.left_margin, section.right_margin, section.top_margin, section.bottom_margin):
        assert margin.inches == pytest.approx(0.75, abs=0.01)
    footer = section.footer.paragraphs[0]._p
    instructions = [f.get(f"{W}instr").strip() for f in footer.iter(f"{W}fldSimple")]
    assert instructions == ["PAGE", "NUMPAGES"]


def test_style_sizes_and_fonts():
    doc, _ = open_docx("T02")
    styles = doc.styles
    normal = styles["Normal"]
    assert normal.font.name == "Calibri" and normal.font.size.pt == 11
    assert 1.1 <= normal.paragraph_format.line_spacing <= 1.15
    assert 18 <= styles["Title"].font.size.pt <= 20
    assert 14 <= styles["Heading 1"].font.size.pt <= 16
    assert 12 <= styles["Heading 2"].font.size.pt <= 13
    assert styles["Caption"].font.size.pt == 9
    assert 9 <= styles["Table Text"].font.size.pt <= 10
    for name in ("Title", "Heading 1", "Heading 2"):
        fonts = styles[name].element.rPr.find(f"{W}rFonts")
        assert fonts.get(f"{W}ascii") == "Calibri" and fonts.get(f"{W}asciiTheme") is None
    assert str(styles["Heading 1"].font.color.rgb) == ds.NAVY
    minimal, _ = open_docx("T02", "minimal")
    assert str(minimal.styles["Heading 1"].font.color.rgb) == ds.BLACK


@pytest.mark.parametrize("fid", ["T02", "T08", "T09"])
def test_headings_use_real_styles_in_order(fid):
    fx = fixture(fid)
    doc, _ = open_docx(fid)
    headings = [(p.style.name, p.text) for p in doc.paragraphs
                if p.style.name == "Title" or p.style.name.startswith("Heading")]
    assert [text for _, text in headings] == fx.headings
    assert headings[0][0] == "Title" and {name for name, _ in headings[1:]} == {"Heading 2"}
    # No level is skipped: Title is outline level 1, sections are level 2.
    title = next(p for p in doc.paragraphs if p.style.name == "Title")
    assert title._p.pPr.find(f"{W}outlineLvl").get(f"{W}val") == "0"


def test_ocr_pages_are_not_forced_onto_new_pages():
    doc, _ = open_docx("T02")
    assert doc.element.body.xml.count('w:type="page"') == 0
    assert len(doc.sections) == 1
    footers = [p.text for p in doc.paragraphs if p.style.name == "Page note"]
    # The running footer is written once by default (finding 2.1), on every page when kept.
    assert footers == ["Page footer: Annual Survey Report 2025 · page 1"]
    data, _ = export(fixture("T02"), "docx", repeats="keep")
    kept = [p.text for p in docx.Document(io.BytesIO(data)).paragraphs if p.style.name == "Page note"]
    assert kept == [f"Page footer: Annual Survey Report 2025 · page {n}" for n in range(1, 5)]


def test_repeated_running_header_is_shown_once_and_nothing_else_is_dropped():
    pages = [page(n, [el("Text", "ACME Sdn Bhd — Confidential", raw_type="page-header"),
                      el("Text", f"Body of page {n + 1}"),
                      el("Text", f"Note {n + 1}", raw_type="footnote")]) for n in range(3)]
    fx = copy.deepcopy(fixture("T01"))
    fx.job = job_of(pages, name="running-header.pdf")
    doc, _ = open_docx(fx)
    texts = [p.text for p in doc.paragraphs]
    assert texts.count("Page header: ACME Sdn Bhd — Confidential") == 1
    assert [f"Body of page {n}" in texts for n in (1, 2, 3)] == [True] * 3
    assert [f"Footnote: Note {n}" in texts for n in (1, 2, 3)] == [True] * 3


# ── Tables ──────────────────────────────────────────────────────────────────


def test_professional_table_header_fill_banding_and_repeat():
    doc, _ = open_docx("T03")
    table = doc.tables[0]
    trs = table._tbl.tr_lst
    assert all(fill(tc) == ds.NAVY for tc in trs[0].tc_lst)
    header_run = table.rows[0].cells[0].paragraphs[0].runs[0]
    assert header_run.bold and str(header_run.font.color.rgb) == ds.WHITE
    assert trs[0].trPr.find(f"{W}tblHeader") is not None
    assert all(tr.trPr.find(f"{W}tblHeader") is None for tr in trs[1:])
    assert all(tr.trPr.find(f"{W}cantSplit") is not None for tr in trs)  # rows never split
    assert {fill(tc) for tr in trs[1:] for tc in tr.tc_lst} == {None, ds.ROW_ALT}  # subtle banding
    borders = table._tbl.tblPr.find(f"{W}tblBorders")
    assert {b.get(f"{W}color") for b in borders} == {ds.BORDER}
    assert {b.get(f"{W}sz") for b in borders} == {"4"}  # thin
    assert all(p.style.name == "Table Text" for row in table.rows for c in row.cells for p in c.paragraphs)


@pytest.mark.parametrize("style", ["minimal", "original"])
def test_plain_presets_have_no_fills(style):
    doc, _ = open_docx("T03", style)
    table = doc.tables[0]
    assert all(fill(tc) is None for tr in table._tbl.tr_lst for tc in tr.tc_lst)
    assert table.rows[0].cells[0].paragraphs[0].runs[0].bold
    assert table._tbl.tr_lst[0].trPr.find(f"{W}tblHeader") is not None


def test_merged_cells_and_two_header_rows():
    doc, _ = open_docx("T05")
    table = doc.tables[0]
    trs = table._tbl.tr_lst
    assert table.cell(0, 0).text == "Region" and table.cell(1, 0)._tc is table.cell(0, 0)._tc  # merged down
    assert table.cell(0, 1)._tc is table.cell(0, 2)._tc and table.cell(0, 1).text == "Sales (units)"
    xml = table._tbl.xml
    assert 'w:gridSpan w:val="2"' in xml and 'w:vMerge w:val="restart"' in xml
    # header_rows() == 2: both rows repeat and are filled (the vMerge continuation too).
    assert all(tr.trPr.find(f"{W}tblHeader") is not None for tr in trs[:2])
    assert all(fill(tc) == ds.NAVY for tc in header_cells(table, 2))
    assert table.cell(0, 1).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER  # spanning header


@pytest.mark.parametrize("fid, row", [("T05", 4), ("T14", 4)])
def test_total_rows_are_bold_with_a_top_rule(fid, row):
    doc, _ = open_docx(fid)
    table = doc.tables[-1]
    tr = table._tbl.tr_lst[row]
    for tc in tr.tc_lst:
        top = tc.find(f"{W}tcPr/{W}tcBorders/{W}top")
        assert top is not None and top.get(f"{W}color") == ds.NAVY
    runs = [r for c in table.rows[row].cells for p in c.paragraphs for r in p.runs if r.text]
    assert runs and all(r.bold for r in runs)
    # Other body rows are not bold.
    assert not any(r.bold for c in table.rows[row - 1].cells for p in c.paragraphs for r in p.runs)


def test_numbers_are_right_aligned_and_text_left():
    doc, _ = open_docx("T03")
    table = doc.tables[0]
    for r, row in enumerate(table.rows):
        cells = row.cells
        assert cells[0].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.LEFT
        for cell in cells[1:]:
            assert cell.paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT, (r, cell.text)
    widths = [c.width.inches for c in table.columns]
    assert widths[0] > widths[1] and sum(widths) == pytest.approx(TEXT_WIDTH, abs=0.02)


@pytest.mark.parametrize("text, expected", [
    ("1,254.50", True), ("(742.10)", True), ("40.8%", True), ("-45.00", True), ("RM 12.00", True),
    ("1,254,300.50", True), ("2104", True), ("$5.90", True),
    ("0012345", False), ("1234567890123456", False), ("01/01/2025", False), ("JV-0001", False),
    ("Revenue", False), ("", False), ("-", False), ("(742.10", False),
])
def test_number_detection(text, expected):
    assert is_number(text) is expected


def test_wide_ledger_goes_landscape_with_its_title():
    doc, _ = open_docx("T07")
    assert len(doc.tables[0].columns) == 7
    assert [s.orientation for s in doc.sections] == [WD_ORIENT.LANDSCAPE]
    section = doc.sections[0]
    assert section.page_width.inches == pytest.approx(A4_H, abs=0.01)
    widths = [c.width.inches for c in doc.tables[0].columns]
    assert sum(widths) == pytest.approx(A4_H - 1.5, abs=0.02)  # fits the landscape text width
    assert all(r.font.size is None for c in doc.tables[0].rows[1].cells for p in c.paragraphs for r in p.runs)


def test_wide_table_landscape_section_returns_to_portrait():
    fx = with_elements("T07", before=[el("Text", "Introduction before the ledger.")],
                       after=[el("Text", "Notes after the ledger.")])
    doc, _ = open_docx(fx)
    assert [s.orientation for s in doc.sections] == [WD_ORIENT.PORTRAIT, WD_ORIENT.LANDSCAPE, WD_ORIENT.PORTRAIT]
    assert doc.sections[2].page_width.inches == pytest.approx(A4_W, abs=0.01)
    order = [kind for kind, _ in body_order(doc)]
    first_break, second_break = [i for i, k in enumerate(order) if k == "sect"]
    assert order.index("tbl") > first_break and order.index("tbl") < second_break  # the table is landscape
    after = [p for kind, p in body_order(doc)[second_break + 1:] if kind == "p"]
    assert any("Notes after the ledger." in "".join(t.text for t in p.iter(f"{W}t")) for p in after)


def test_long_table_flows_without_breaking_rows():
    doc, _ = open_docx("T04")
    assert len(doc.tables) == 3
    assert [s.orientation for s in doc.sections] == [WD_ORIENT.PORTRAIT]  # 5 columns fit in portrait
    for table in doc.tables:
        trs = table._tbl.tr_lst
        assert len(trs) == 101
        assert trs[0].trPr.find(f"{W}tblHeader") is not None
        assert all(tr.trPr.find(f"{W}cantSplit") is not None for tr in trs)


def test_key_information_tables_are_styled_the_same_way():
    doc, _ = open_docx("T13")
    key = doc.tables[0]
    assert [c.text for c in key.rows[0].cells][:2] == ["Field", "Value"]
    assert all(fill(tc) == ds.NAVY for tc in key._tbl.tr_lst[0].tc_lst)
    assert key._tbl.tr_lst[0].trPr.find(f"{W}tblHeader") is not None
    assert sum(c.width.inches for c in key.columns) == pytest.approx(TEXT_WIDTH, abs=0.02)
    assert doc.paragraphs[0].style.name == "Heading 1"


# ── Pictures ────────────────────────────────────────────────────────────────


def embedded_sizes(doc) -> list[tuple[int, int]]:
    sizes = []
    for shape in doc.inline_shapes:
        rid = shape._inline.graphic.graphicData.pic.blipFill.blip.embed
        blob = doc.part.related_parts[rid].blob
        with Image.open(io.BytesIO(blob)) as image:
            sizes.append(image.size)
    return sizes


def test_large_pictures_fit_the_text_width_and_keep_their_aspect_ratio():
    doc, data = open_docx("T23")
    shapes = doc.inline_shapes
    assert len(shapes) == 8
    for shape in shapes:
        assert shape.width.inches <= TEXT_WIDTH + 0.01
        assert shape.width / shape.height == pytest.approx(1.5, rel=0.01)  # 2400x1600 and 1200x800
    # Crops far sharper than needed are down-sampled (smaller file), keeping the ratio.
    for width, height in embedded_sizes(doc):
        assert width <= TEXT_WIDTH * 220 * 1.25 and width / height == pytest.approx(1.5, rel=0.01)
    print(f"\nT23 docx: {len(data) / 1024:.0f} KiB")
    assert len(data) < 2_000_000


def test_small_pictures_are_not_upscaled():
    doc, _ = open_docx("T09")  # a 480x300 crop
    shape = doc.inline_shapes[0]
    assert shape.width.inches == pytest.approx(480 / 96, abs=0.01)
    assert shape.height.inches == pytest.approx(300 / 96, abs=0.01)


def test_tall_pictures_are_limited_in_height():
    doc, _ = open_docx("T10")  # 640x900: would be 9.4" tall at 96 dpi
    shape = doc.inline_shapes[0]
    assert shape.height.inches <= 0.6 * (A4_H - 1.5) + 0.01
    assert shape.width / shape.height == pytest.approx(640 / 900, rel=0.01)


def picture_paragraph_index(doc) -> list[int]:
    return [i for i, p in enumerate(doc.paragraphs) if p._p.find(f".//{W}drawing") is not None]


@pytest.mark.parametrize("fid, caption", [("T09", "Figure 3.1: Evaporation from the sea"),
                                          ("T10", "Figure 1: Parts of a flowering plant")])
def test_captions_sit_right_under_their_picture(fid, caption):
    doc, _ = open_docx(fid)
    (index,) = picture_paragraph_index(doc)
    picture_p, after = doc.paragraphs[index], doc.paragraphs[index + 1]
    assert picture_p.paragraph_format.keep_with_next
    assert after.style.name == "Caption" and after.text.startswith(caption)


def test_generated_description_is_labelled_and_is_the_alt_text():
    doc, _ = open_docx("T09")
    shape = doc.inline_shapes[0]
    assert shape._inline.docPr.get("descr") == "A diagram showing the sun heating the sea and vapour rising."
    generated = [p for p in doc.paragraphs if p.style.name == "Generated description"]
    assert [p.text for p in generated] == [
        "Image description (generated): A diagram showing the sun heating the sea and vapour rising."]


def test_every_caption_of_the_image_heavy_document_follows_its_photo():
    doc, _ = open_docx("T23")
    for n, index in enumerate(picture_paragraph_index(doc), start=1):
        assert doc.paragraphs[index + 1].text.startswith(f"Photo {n}: site visit")


# ── Formulas ────────────────────────────────────────────────────────────────


def test_formulas_are_word_equations_with_their_latex_source():
    fx = fixture("T08")
    doc, _ = open_docx(fx)
    equations = [p for p in doc.paragraphs if p._p.find(f"{M}oMathPara") is not None]
    assert len(equations) == len(fx.formulas)
    assert all(p.alignment == WD_ALIGN_PARAGRAPH.CENTER for p in equations)
    math_text = ["".join(t.text for t in p._p.iter(f"{M}t")) for p in equations]
    assert math_text[0] == "x=−b±b2−4ac2a"  # fraction, root and superscript are structures
    assert equations[0]._p.find(f".//{M}f") is not None and equations[0]._p.find(f".//{M}rad") is not None
    assert equations[1]._p.find(f".//{M}nary/{M}naryPr/{M}chr").get(f"{M}val") == "∫"
    assert equations[2]._p.find(f".//{M}d//{M}m") is not None  # the matrix inside brackets
    assert "π" in math_text[3]
    sources = [p.text for p in doc.paragraphs if p.style.name == "Formula source"]
    assert sources == [f"LaTeX source: {f}" for f in fx.formulas]  # exact, retrievable
    for p in equations:  # each source stays with its equation
        assert p.paragraph_format.keep_with_next


def test_unconvertible_formula_falls_back_to_readable_text():
    doc, _ = open_docx("T24")  # \input / \href: refused by the MathML sanitiser
    assert doc.element.body.find(f".//{M}oMathPara") is None
    paragraphs = doc.paragraphs
    i = next(i for i, p in enumerate(paragraphs) if p.style.name == "Formula source")
    readable = paragraphs[i - 1]
    assert readable.alignment == WD_ALIGN_PARAGRAPH.CENTER and readable.runs[0].font.name == ds.MATH_FONT
    assert readable.text.endswith("x + 1 / 2")  # formula_to_readable's form
    assert paragraphs[i].text.endswith(r"\(\input{secret}\href{http://evil.example}{x} + \frac{1}{2}\)")


@pytest.mark.parametrize("latex", [
    r"\sum_{i=1}^{n} i = \frac{n(n+1)}{2}", r"\sqrt[3]{x} + \hat{x} + \bar{y}", r"\left( \frac{a}{b} \right)",
    r"\text{if } x \geq 0", r"\vec{u} \cdot \mathbf{v}", r"\binom{n}{k}", r"\begin{cases} a & b \\ c & d\end{cases}",
    r"\lim_{x\to 0} \frac{\sin x}{x} = 1", r"\overline{AB}", r"\mathbb{R}^n",
])
def test_common_latex_converts_to_omml(latex):
    omml = latex_to_omml(latex)
    assert omml is not None and omml.tag == f"{M}oMathPara"


# ── Content, presets, size and speed ────────────────────────────────────────


def test_corrections_appear():
    fx = fixture("T20")
    doc, data = open_docx(fx)
    text = docx_text(data)
    assert "Meeting Minutes" in text and "Attendees: Aisha, Ben, Chong" in text
    assert "Minuts" not in text and "Atendees" not in text
    assert doc.tables[0].cell(1, 1).text == "Chong"


@pytest.mark.parametrize("style", ds.STYLES)
@pytest.mark.parametrize("fid", ["T03", "T05", "T07", "T08", "T09", "T12", "T17", "T18", "T23", "T24"])
def test_every_preset_writes_a_valid_file_with_the_same_content(fid, style):
    fx = fixture(fid)
    doc, data = open_docx(fx, style)
    text = squash(docx_text(data))
    assert all(squash(t) in text for t in fx.text)
    ocr_tables = doc.tables[len(doc.tables) - len(fx.tables):]  # key information tables come first
    assert len(doc.tables) >= len(fx.tables)
    for table, rows in zip(ocr_tables, fx.tables):
        assert [[c.text for c in row.cells] for row in table.rows][-1][-1] == rows[-1][-1]
    assert len(doc.inline_shapes) == fx.pictures


def test_presets_change_presentation_only():
    texts = {s: docx_text(open_docx("T05", s)[1]) for s in ds.STYLES}
    assert texts["professional"] == texts["minimal"] == texts["original"]


def test_large_document_is_quick_and_small():
    fx = fixture("T22")
    start = time.perf_counter()
    data, _ = export(fx, "docx")
    seconds = time.perf_counter() - start
    print(f"\nT22 (50 pages) docx: {seconds:.2f} s, {len(data) / 1024:.0f} KiB")
    doc = docx.Document(io.BytesIO(data))
    assert len(doc.tables) == 10 and doc.element.body.xml.count('w:type="page"') == 0
    assert seconds < 15
    assert len(data) < 500_000
