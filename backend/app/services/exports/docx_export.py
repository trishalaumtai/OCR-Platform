"""Word (.docx) with python-docx.

Structure (for screen readers and Word's navigation pane; no accessibility conformance is claimed):
Title -> "Title" style with outline level 1, Section-header -> "Heading 2" when the document has a
Title, else "Heading 1" (so heading levels never skip); captions -> "Caption" style; list items ->
"List Bullet"; page header/footer/footnote -> small grey text with a "Page header:"/"Page footer:"/
"Footnote:" label; other text -> paragraphs (line breaks kept). Core properties: title (the
document name) and language (of the labels). Key information, when extracted, comes first under a
"Heading 1" as a table with a repeating header row (line items under a "Heading 2"). Tables
become real Word tables with the first row as a repeating, bold header row and merged cells where
the LaTeX uses ``\\multicolumn`` / ``\\multirow``; a table that cannot be read as a grid is shown
as its source in a monospace paragraph. Formulas -> their readable form, centred. Pictures -> the
crop (at most 6 inches wide) with the generated description as alt text and as a paragraph
labelled "(generated)" in its own "Generated description" style; a missing crop -> an "Image unavailable" line. Each OCR page starts on a new page.
The words the exporter adds itself (image labels) are in the export's language (English or Malay).
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any, Mapping

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .common import (
    Labels,
    ParsedTable,
    clean_text,
    element_text,
    formula_to_readable,
    load_crop,
    parse_latex_table,
    raw_type,
)

GREY = RGBColor(0x78, 0x71, 0x6C)
MAX_WIDTH_IN = 6.0


def _add_lines(paragraph, text: str, *, bold=False, italic=False, size=None, color=None, font=None):
    for i, line in enumerate(clean_text(text).split("\n")):
        run = paragraph.add_run()
        if i > 0:
            run.add_break()  # the line break comes before this line's text
        run.add_text(line)
        run.bold = bold or None
        run.italic = italic or None
        if size:
            run.font.size = size
        if color is not None:
            run.font.color.rgb = color
        if font:
            run.font.name = font
            rpr = run._r.get_or_add_rPr()
            fonts = rpr.find(qn("w:rFonts"))
            if fonts is not None:
                fonts.set(qn("w:hAnsi"), font)
                fonts.set(qn("w:cs"), font)
    return paragraph


def _mark_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def _add_table(doc, parsed: ParsedTable) -> None:
    rows, cols = len(parsed.rows), parsed.width
    table = doc.add_table(rows=rows, cols=cols)
    try:
        table.style = "Table Grid"
    except (KeyError, ValueError):  # pragma: no cover - style missing from a custom template
        pass
    head = parsed.header_rows()
    for r0, c0, r1, c1 in parsed.merges:
        table.cell(r0, c0).merge(table.cell(r1, c1))
    covered = parsed.covered()
    for r, row in enumerate(parsed.rows):
        if r < head:
            _mark_header(table.rows[r])
        for c, text in enumerate(row):
            if covered.get((r, c), False) is None:
                continue
            paragraph = table.cell(r, c).paragraphs[0]
            _add_lines(paragraph, text, bold=r < head)


def _set_alt_text(inline_shape, description: str, name: str) -> None:
    doc_pr = inline_shape._inline.docPr
    doc_pr.set("descr", clean_text(description))
    doc_pr.set("title", clean_text(name))


GENERATED_STYLE = "Generated description"


def _generated_style(doc):
    """A paragraph style for generated image descriptions: indented, italic, grey."""
    from docx.enum.style import WD_STYLE_TYPE

    try:
        return doc.styles[GENERATED_STYLE]
    except KeyError:
        style = doc.styles.add_style(GENERATED_STYLE, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = doc.styles["Normal"]
        style.font.italic = True
        style.font.color.rgb = GREY
        style.paragraph_format.left_indent = Inches(0.3)
        return style


def _outline_level(paragraph, level: int) -> None:
    """Makes a paragraph a heading of ``level`` (0 = top) for navigation and screen readers."""
    outline = OxmlElement("w:outlineLvl")
    outline.set(qn("w:val"), str(level))
    paragraph._p.get_or_add_pPr().append(outline)


def _simple_table(doc, headers: list[str], rows: list[list[Any]], *, row_headers: bool = False) -> None:
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    try:
        table.style = "Table Grid"
    except (KeyError, ValueError):  # pragma: no cover
        pass
    _mark_header(table.rows[0])
    for c, text in enumerate(headers):
        _add_lines(table.cell(0, c).paragraphs[0], text, bold=True)
    for r, row in enumerate(rows, start=1):
        for c, value in enumerate(row):
            _add_lines(table.cell(r, c).paragraphs[0], "" if value is None else str(value), bold=row_headers and c == 0)


def _add_key_information(doc, fields: Mapping[str, Any], t: Labels) -> None:
    from .fields_export import (
        category_label,
        has_line_items,
        key_headers,
        key_rows,
        line_item_headers,
        line_item_rows,
    )

    _add_lines(doc.add_paragraph(style="Heading 1"), t("key_information"))
    _add_lines(doc.add_paragraph(), f"{t('document_type')}: {category_label(fields, t)}")
    rows = [[r.field, r.value, r.normalised, r.source, r.page, r.evidence] for r in key_rows(fields, t)]
    _simple_table(doc, key_headers(t), rows, row_headers=True)
    if has_line_items(fields):
        _add_lines(doc.add_paragraph(style="Heading 2"), t("line_items"))
        _simple_table(doc, line_item_headers(t), line_item_rows(fields))
    _add_form_sections(doc, fields, t)
    doc.add_page_break()


def _add_form_sections(doc, fields: Mapping[str, Any], t: Labels) -> None:
    """"Form fields" and "Checkboxes" under "Heading 2" (each only when present). A box's state is
    written as words ("Ticked" / "Not ticked") beside its glyph, never as a glyph alone."""
    from .fields_export import (
        CHECKED_GLYPH,
        UNCHECKED_GLYPH,
        checkbox_headers,
        checkbox_rows,
        form_headers,
        form_label,
        form_rows,
        has_checkboxes,
        has_form_fields,
        tick_state,
        yes_no,
    )

    if has_form_fields(fields):
        _add_lines(doc.add_paragraph(style="Heading 2"), form_label(t, "form_fields"))
        rows = [[r.label, r.value, r.page, r.evidence] for r in form_rows(fields)]
        _simple_table(doc, form_headers(t), rows, row_headers=True)
    if has_checkboxes(fields):
        _add_lines(doc.add_paragraph(style="Heading 2"), form_label(t, "checkboxes"))
        rows = [
            [r.group, r.label, f"{CHECKED_GLYPH if r.checked else UNCHECKED_GLYPH} {tick_state(r.checked, t)}", r.page,
             yes_no(r.corrected, t)]
            for r in checkbox_rows(fields)
        ]
        _simple_table(doc, checkbox_headers(t, state=True), rows)
        _add_lines(doc.add_paragraph(), form_label(t, "checkbox_note"), italic=True, color=GREY)


def _add_picture(doc, element: Mapping[str, Any], crops: Mapping[str, bytes], number: int, page: int, t: Labels) -> None:
    description = clean_text(element.get("description")).strip()
    text = element_text(element).strip()
    crop = load_crop(crops, element.get("image_url"))
    if crop:
        width_in = min(MAX_WIDTH_IN, crop.width / 96)
        paragraph = doc.add_paragraph()
        shape = paragraph.add_run().add_picture(io.BytesIO(crop.png), width=Inches(width_in))
        _set_alt_text(shape, description or t("image_from_page", n=number, p=page), t("image_n", n=number))
    else:
        _add_lines(doc.add_paragraph(), t("image_unavailable", n=number, p=page), italic=True, color=GREY)
    if description:
        paragraph = doc.add_paragraph(style=_generated_style(doc))
        _add_lines(paragraph, t("image_description") + ": ", bold=True)
        _add_lines(paragraph, description, italic=True)
    if text:
        paragraph = doc.add_paragraph()
        _add_lines(paragraph, t("text_in_image") + ": ", bold=True)
        _add_lines(paragraph, text)


def write_docx(
    job: Mapping[str, Any], result: Mapping[str, Any], crops: Mapping[str, bytes], name: str, out,
    language: str = "en", fields: Mapping[str, Any] | None = None,
) -> None:
    t = Labels(language)
    doc = Document()
    props = doc.core_properties
    props.title = clean_text(name)[:255]
    props.author = "OCR Platform"
    props.last_modified_by = "OCR Platform"
    props.comments = ""
    props.language = t.lang  # the language of the labels; the OCR text may be in any language
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    props.created = now
    props.modified = now

    if fields is not None:
        _add_key_information(doc, fields, t)
    has_title = any(
        e.get("type") == "Title" and element_text(e).strip()
        for p in result.get("pages") or []
        for e in p.get("elements") or []
    )
    section_style = "Heading 2" if has_title else "Heading 1"
    pictures = 0
    for page_index, page in enumerate(result.get("pages") or []):
        if page_index > 0:
            doc.add_page_break()
        page_number = (page.get("page_number") or 0) + 1
        for element in page.get("elements") or []:
            kind = element.get("type")
            text = element_text(element).strip()
            if kind == "Picture":
                pictures += 1
                _add_picture(doc, element, crops, pictures, page_number, t)
                continue
            if not text:
                continue
            if kind == "Title":
                paragraph = doc.add_paragraph(style="Title")
                _outline_level(paragraph, 0)
                _add_lines(paragraph, text)
            elif kind == "Section-header":
                _add_lines(doc.add_paragraph(style=section_style), text)
            elif kind == "Caption":
                _add_lines(doc.add_paragraph(style="Caption"), text)
            elif kind == "Formula":
                paragraph = doc.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _add_lines(paragraph, formula_to_readable(text), font="Cambria Math")
            elif kind == "Table":
                parsed = parse_latex_table(text)
                if parsed:
                    _add_table(doc, parsed)
                    doc.add_paragraph()
                else:
                    _add_lines(doc.add_paragraph(), text, font="Courier New", size=Pt(9))
            elif raw_type(element) == "list-item":
                _add_lines(doc.add_paragraph(style="List Bullet"), text)
            elif raw_type(element) in ("page-header", "page-footer", "footnote"):
                paragraph = doc.add_paragraph()
                _add_lines(paragraph, t(raw_type(element).replace("-", "_")) + ": ", bold=True, size=Pt(8), color=GREY)
                _add_lines(paragraph, text, size=Pt(8), color=GREY)
            else:
                _add_lines(doc.add_paragraph(), text)
    doc.save(out)
