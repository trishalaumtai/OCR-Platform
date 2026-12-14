"""HTML (.html): one self-contained, semantic, responsive report page.

- **Self-contained and inert.** No scripts, no event handlers, no external resources: a
  Content-Security-Policy meta tag (``default-src 'none'; img-src data:; style-src 'unsafe-inline';
  base-uri 'none'; form-action 'none'``) allows only the inline style sheet and ``data:`` images.
  Every piece of document text is escaped. Picture crops are embedded as ``data:`` URLs with their
  original bytes (PNG/JPEG/GIF/WebP; other formats are converted to PNG). There is no separate
  "assets" variant: an image-heavy document gives a large single file (about 4/3 of its crops' size).
- **Presentation** follows the export design system (style.py) through ``theme(style)``:
  ``professional`` (default: navy headings, navy table headers, teal accents, banded rows),
  ``minimal`` (black and white, ruled headers) or ``original`` (as plain as possible). Presets never
  change values. White background, a readable column (max 860px) that narrows on small screens,
  compact spacing, and a print style sheet (A4 margins, table headers repeated on each page, no row,
  figure or formula split across pages, no clipped wide tables).
- ``<html lang="und">``: the document's language is not known, so it is not guessed. The words the
  exporter adds itself (page headings, image labels, ...) are English or Malay, chosen per export,
  and each element holding them carries its own ``lang`` ("en" / "ms").
- Structure: everything is inside ``<main>``. The report header holds the single top ``<h1>``: the
  document's first element when that is a Title, else the file name (the file name, page count and
  number of reviewer corrections are shown below it). A ``<nav>`` table of contents links every
  heading when there are three or more. One ``<section>`` per OCR page with its own ``<h2>``
  ("Page N of M", styled as a divider). Title -> ``<h1>``, Section-header -> ``<h2>`` (key
  information sub-tables ``<h3>`` under their ``<h2>``), so heading levels never skip. List items ->
  ``<ul>``. Page headers/footers/footnotes -> small text with a visible label. Text the OCR read
  with low confidence (< 0.5) is marked with a visible "Low OCR confidence" badge; the service's
  warnings are listed in a "Processing notes" box.
- Key information (when extracted): a section before the pages with tables (caption, column headers
  with ``scope="col"``, row headers) for the fields, line items, form fields and checkboxes.
- Tables -> ``<table>`` in a horizontally scrolling region, with a ``<caption>`` (the Caption right
  before it, else "Table N"), header rows in ``<thead>`` (``<th scope="col"/"colgroup">``), merged
  cells as colspan/rowspan, numeric columns right-aligned with tabular figures, and recognised total
  rows ruled. A table that cannot be read as a grid is shown as its source in ``<pre>``.
- Formulas -> MathML (``<math display="block" alttext="readable text">``, made by latex2mathml and
  rebuilt from an allow-list: see mathml.py); when that fails, readable text with ``role="math"``
  and an ``aria-label``. The LaTeX is always in a ``<details>``.
- Pictures -> ``<figure>`` with the crop (``width``/``height`` attributes, scaled with
  ``max-width:100%; height:auto`` so the aspect ratio is kept; alt = the description, else a neutral
  label) and a ``<figcaption>`` holding the document's caption (the Caption directly after the
  picture, or directly before it). Generated descriptions are labelled "(generated)", styled
  differently and kept apart from the document's own text.
- The user's corrections are applied. No accessibility standard conformance is claimed; this is a
  best-effort semantic structure.
"""

from __future__ import annotations

import base64
import re
from html import escape
from typing import Any, Mapping

from .common import (
    Labels,
    ParsedTable,
    clean_text,
    correction_records,
    document_name,
    element_text,
    formula_to_readable,
    load_crop,
    page_label,
    parse_latex_table,
    raw_type,
)
from .style import FONT_FALLBACKS, MONO_FONT, WARNING, theme

CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
LOW_CONFIDENCE = 0.5

_WORDS = {
    "en": {
        "report": "OCR document",
        "corrections": "{n} correction(s) made during review are included",
        "notes": "Processing notes",
        "low_confidence": "Low OCR confidence",
    },
    "ms": {
        "report": "Dokumen OCR",
        "corrections": "{n} pembetulan semasa semakan disertakan",
        "notes": "Nota pemprosesan",
        "low_confidence": "Keyakinan OCR rendah",
    },
}

# A cell that reads as a number or amount: "1,254.50", "(742.10)", "-45.00", "RM 4.50", "40.8%", "-".
_NUMBER = re.compile(
    r"^[(\-−+]?\s*(?:RM|USD|EUR|SGD|S\$|\$|€|£|¥)?\s*[(\-−]?\d[\d,  ]*(?:[.,]\d+)?\s*%?\)?$|^[-–—]$"
)
_TOTAL = re.compile(r"^\s*(?:grand\s+|sub\s*-?\s*)?total\b|^\s*jumlah\b", re.IGNORECASE)


def is_numeric_cell(text: str) -> bool:
    return bool(_NUMBER.match(text.strip())) if text.strip() else False


def numeric_columns(parsed: ParsedTable, head: int) -> set[int]:
    """Columns whose body cells (below ``head`` header rows) are all numbers or dashes, with at least
    one real number: these are right-aligned."""
    out: set[int] = set()
    for c in range(parsed.width):
        cells = [row[c].strip() for row in parsed.rows[head:] if row[c].strip()]
        if cells and all(is_numeric_cell(x) for x in cells) and any(any(ch.isdigit() for ch in x) for x in cells):
            out.add(c)
    return out


def _hex(value: str | None, fallback: str = "transparent") -> str:
    return f"#{value}" if value else fallback


def style_sheet(style: str) -> str:
    th = theme(style)
    filled = th.header_fill is not None
    accent_light = "#E6F4F1" if th.name == "professional" else "#F2F2F2"
    head_rule = "0" if filled else f"2px solid {_hex(th.heading)}"
    band = (f"tbody tr:nth-child(even) > td, tbody tr:nth-child(even) > th {{ background: {_hex(th.band_fill)}; }}"
            if th.band_fill else "")
    return f"""
:root {{ --heading: {_hex(th.heading)}; --accent: {_hex(th.accent)}; --accent-light: {accent_light};
  --text: {_hex(th.text)}; --muted: {_hex(th.muted)}; --border: {_hex(th.border)};
  --head-bg: {_hex(th.header_fill)}; --head-text: {_hex(th.header_text)}; --total: {_hex(th.total_border)};
  --warning: #{WARNING}; color-scheme: light; }}
* {{ box-sizing: border-box; }}
html {{ background: #FFFFFF; -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }}
body {{ margin: 0; background: #FFFFFF; color: var(--text);
  font: 15px/1.55 {FONT_FALLBACKS}; }}
main {{ max-width: 860px; margin: 0 auto; padding: 32px 28px 56px; }}
h1, h2, h3 {{ color: var(--heading); line-height: 1.25; overflow-wrap: anywhere; }}
h1 {{ font-size: 1.75rem; margin: 0 0 .35em; }}
h2 {{ font-size: 1.3rem; margin: 1.6em 0 .5em; }}
h3 {{ font-size: 1.08rem; margin: 1.3em 0 .4em; }}
p {{ margin: 0 0 .7em; }}
ul {{ margin: 0 0 .8em; padding-left: 1.4em; }}
li {{ margin: .15em 0; }}
p, li, caption, figcaption, summary {{ overflow-wrap: anywhere; }}
/* Cells break between words only: "anywhere" would let a narrow screen squeeze a column to one
   letter per line; a table wider than the screen scrolls in its .table-wrap instead. */
td, th {{ overflow-wrap: break-word; min-width: 3.5em; }}
a {{ color: var(--accent); }}
.report-header {{ border-bottom: 3px solid var(--accent); padding-bottom: .8em; margin-bottom: 1.2em; }}
.eyebrow {{ margin: 0 0 .3em; font-size: .75rem; font-weight: 600; letter-spacing: .08em;
  text-transform: uppercase; color: var(--accent); }}
.meta {{ margin: 0; color: var(--muted); font-size: .85rem; }}
.meta > span + span::before {{ content: " \\00B7  "; }}
.document-name {{ overflow-wrap: anywhere; }}
.notice {{ background: var(--warning); border-left: 4px solid #C99A06; padding: .6em .9em; margin: 1em 0;
  font-size: .9rem; }}
.notice h2 {{ font-size: .95rem; margin: 0 0 .3em; color: var(--text); }}
.notice ul {{ margin: 0; }}
nav.toc {{ border: 1px solid var(--border); border-radius: 4px; padding: .6em 1em; margin: 1em 0 1.4em;
  font-size: .9rem; }}
nav.toc ul {{ margin: 0; padding-left: 1.1em; }}
nav.toc .level-1 {{ font-weight: 600; }}
nav.toc .level-3 {{ margin-left: 1em; }}
section.page {{ margin-top: 1.6em; }}
h2.page-heading {{ display: flex; align-items: center; gap: .75em; margin: 2em 0 1em; font-size: .72rem;
  font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }}
h2.page-heading::after {{ content: ""; flex: 1; border-top: 1px solid var(--border); }}
section.page:first-of-type h2.page-heading {{ margin-top: .5em; }}
.page-furniture {{ font-size: .8rem; color: var(--muted); }}
.furniture-label {{ font-weight: 600; }}
.caption {{ font-style: italic; color: var(--muted); }}
.badge {{ display: inline-block; margin-right: .5em; padding: 0 .45em; border-radius: 3px; font-size: .72rem;
  font-weight: 600; background: var(--warning); color: var(--text); vertical-align: .1em; }}
.low-confidence {{ border-left: 3px solid #C99A06; padding-left: .6em; }}
.table-wrap {{ overflow-x: auto; margin: 1em 0 1.3em; border: 1px solid var(--border); border-radius: 4px; }}
.table-wrap:focus {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
table {{ border-collapse: collapse; width: 100%; font-size: .88rem; line-height: 1.4; }}
caption {{ caption-side: top; text-align: left; padding: .55em .75em; font-weight: 600; color: var(--heading);
  border-bottom: 1px solid var(--border); }}
th, td {{ padding: .4em .7em; text-align: left; vertical-align: top; border-bottom: 1px solid var(--border); }}
thead th {{ background: var(--head-bg); color: var(--head-text); font-weight: 600; border-bottom: {head_rule};
  vertical-align: bottom; }}
thead th + th {{ border-left: 1px solid {"rgba(255,255,255,.18)" if filled else "transparent"}; }}
tbody th {{ font-weight: 600; }}
{band}
tbody tr:last-child > td, tbody tr:last-child > th {{ border-bottom: 0; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
thead th.num {{ text-align: right; }}
tr.total > td, tr.total > th {{ font-weight: 600; border-top: 2px solid var(--total); }}
pre {{ white-space: pre-wrap; overflow-wrap: anywhere; margin: .5em 0; padding: .6em .8em;
  border: 1px solid var(--border); border-radius: 4px; font: .82rem/1.45 {MONO_FONT}, Menlo, monospace; }}
.formula {{ margin: 1em 0; text-align: center; }}
.formula math {{ font-size: 1.1rem; }}
.formula p {{ font-family: "Cambria Math", "STIX Two Math", serif; font-size: 1.1rem; margin: .25em 0; }}
.formula details {{ text-align: left; font-size: .8rem; color: var(--muted); }}
figure {{ margin: 1.3em 0; }}
figure img {{ display: block; max-width: 100%; height: auto; margin: 0 auto; border: 1px solid var(--border);
  border-radius: 3px; }}
figcaption {{ margin-top: .55em; font-size: .88rem; }}
figcaption p {{ margin: .3em 0; }}
figcaption .caption {{ color: var(--text); }}
.generated {{ background: var(--accent-light); border-left: 3px solid var(--accent); padding: .45em .75em;
  border-radius: 0 3px 3px 0; }}
.generated-label {{ font-weight: 600; color: var(--accent); }}
.unavailable {{ font-style: italic; color: var(--muted); border: 1px dashed var(--border); padding: .8em;
  text-align: center; }}
section.key-information {{ margin: 1.5em 0; }}
.note {{ font-size: .85rem; color: var(--muted); }}
@media (max-width: 640px) {{
  body {{ font-size: 14px; }}
  main {{ padding: 18px 14px 36px; }}
  h1 {{ font-size: 1.45rem; }}
  th, td {{ padding: .35em .5em; }}
}}
@media print {{
  @page {{ size: A4; margin: 16mm 14mm 18mm; }}
  html, body {{ background: #FFFFFF; }}
  body {{ font-size: 10.5pt; }}
  main {{ max-width: none; padding: 0; }}
  a {{ color: inherit; text-decoration: none; }}
  nav.toc {{ break-inside: avoid; }}
  .table-wrap {{ overflow: visible; border: 0; }}
  table {{ font-size: 8.5pt; }}
  thead {{ display: table-header-group; }}
  tr, img, figure, .formula, .generated, .notice {{ break-inside: avoid; page-break-inside: avoid; }}
  h1, h2, h3, caption {{ break-after: avoid; page-break-after: avoid; }}
  thead th, .generated, .badge, .notice, tbody tr {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  figure img {{ max-height: 230mm; width: auto; }}
  details > summary {{ list-style: none; }}
}}
""".strip()


def _e(text: str) -> str:
    return escape(clean_text(text), quote=True)


def _lines(text: str) -> str:
    """Escaped text with its line breaks kept."""
    return "<br>\n".join(_e(line) for line in clean_text(text).split("\n"))


def _table_html(parsed: ParsedTable, caption: str, table_id: str, caption_lang: str = "") -> str:
    head_rows = parsed.header_rows() if len(parsed.rows) > 1 else 0
    covered = parsed.covered()
    numeric = numeric_columns(parsed, head_rows)
    out = [
        f'<div class="table-wrap" role="region" tabindex="0" aria-labelledby="{table_id}">',
        f'<table>\n<caption id="{table_id}"{caption_lang}>{_e(caption)}</caption>',
    ]
    for r, row in enumerate(parsed.rows):
        if r == 0 and head_rows:
            out.append("<thead>")
        if r == head_rows:
            out.append("<tbody>")
        cells = []
        for c, text in enumerate(row):
            merge = covered.get((r, c), False)
            if merge is None:
                continue  # hidden inside a merged cell
            attrs = ""
            colspan = rowspan = 1
            if merge:
                r0, c0, r1, c1 = merge
                rowspan, colspan = r1 - r0 + 1, c1 - c0 + 1
                if rowspan > 1:
                    attrs += f' rowspan="{rowspan}"'
                if colspan > 1:
                    attrs += f' colspan="{colspan}"'
            if c in numeric and colspan == 1:
                attrs = ' class="num"' + attrs
            if r < head_rows:
                scope = "colgroup" if colspan > 1 else "col"
                cells.append(f'<th scope="{scope}"{attrs}>{_e(text)}</th>')
            else:
                cells.append(f"<td{attrs}>{_e(text)}</td>")
        first = next((x for x in row if x.strip()), "")
        total = r >= head_rows and bool(_TOTAL.match(first))
        out.append(('<tr class="total">' if total else "<tr>") + "".join(cells) + "</tr>")
        if r == head_rows - 1:
            out.append("</thead>")
    if len(parsed.rows) > head_rows:
        out.append("</tbody>")
    out.append("</table>\n</div>")
    return "\n".join(out)


def _crop_src(crops: Mapping[str, bytes], image_url: Any) -> tuple[str, int, int] | None:
    """(data URL, width, height) for a crop: original bytes when browsers show them, else PNG."""
    from .images import detect_crop

    if not isinstance(image_url, str) or not image_url:
        return None
    crop = detect_crop(crops.get(image_url))
    if crop is not None and crop.ext in ("png", "jpg", "gif", "webp"):
        data, media_type, width, height = crop.data, crop.media_type, crop.width, crop.height
    else:
        converted = load_crop(crops, image_url)
        if converted is None:
            return None
        data, media_type, width, height = converted.png, "image/png", converted.width, converted.height
    return f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}", width, height


class _Builder:
    def __init__(self, crops: Mapping[str, bytes], t: Labels) -> None:
        self.crops = crops
        self.t = t
        self.words = _WORDS[t.lang]
        self.lang = f' lang="{t.lang}"'
        self.tables = 0
        self.figures = 0
        self.headings: list[tuple[str, int, str, bool]] = []  # id, level, text, is a generated label
        self.skip: set[tuple[Any, int]] = set()  # elements already shown (the promoted title)

    def heading(self, level: int, text: str, *, generated: bool = False, css: str = "") -> str:
        heading_id = f"h-{len(self.headings) + 1}"
        self.headings.append((heading_id, level, text, generated))
        lang = self.lang if generated else ""
        cls = f' class="{css}"' if css else ""
        return f'<h{level} id="{heading_id}"{cls}{lang}>{_e(text)}</h{level}>'

    def toc(self) -> str:
        if len(self.headings) < 3:
            return ""
        items = "\n".join(
            f'<li class="level-{level}"><a href="#{hid}"{self.lang if generated else ""}>{_e(text)}</a></li>'
            for hid, level, text, generated in self.headings
        )
        return f'<nav class="toc" aria-label="{_e(self.t("contents"))}">\n<ul>\n{items}\n</ul>\n</nav>'

    def key_information(self, fields: Mapping[str, Any]) -> str:
        from .fields_export import (
            category_label,
            has_line_items,
            key_headers,
            key_rows,
            line_item_headers,
            line_item_rows,
        )

        t = self.t
        parts = ['<section class="key-information">', self.heading(2, t("key_information"), generated=True)]
        parts.append(
            f'<p{self.lang}>{_e(t("document_type"))}: {_e(category_label(fields, t))}</p>'
        )
        headers = key_headers(t)
        page_column = len(headers) - 2  # Field, Value, Normalised, Source, Page, Evidence
        head = "".join(
            f'<th scope="col"{" class=\"num\"" if i == page_column else ""}>{_e(h)}</th>' for i, h in enumerate(headers)
        )
        rows = []
        for row in key_rows(fields, t):
            cells = [
                _e(row.value),
                _e(row.normalised),
                _e(row.source),
                "" if row.page is None else str(row.page),
                _e(row.evidence),
            ]
            rows.append(
                f'<tr><th scope="row">{_e(row.field)}</th>'
                + "".join(f'<td{" class=\"num\"" if i + 1 == page_column else ""}>{c}</td>' for i, c in enumerate(cells))
                + "</tr>"
            )
        parts.append(
            '<div class="table-wrap" role="region" tabindex="0" aria-labelledby="key-information-caption">\n'
            f'<table>\n<caption id="key-information-caption"{self.lang}>{_e(t("key_information"))}</caption>\n'
            f"<thead><tr>{head}</tr></thead>\n<tbody>\n" + "\n".join(rows) + "\n</tbody>\n</table>\n</div>"
        )
        if has_line_items(fields):
            parts.append(self.heading(3, t("line_items"), generated=True))
            item_rows = [["" if c is None else str(c) for c in row] for row in line_item_rows(fields)]
            # Quantity, prices, amounts, page and table numbers: right-aligned like the document's tables.
            numeric = {
                c for c in range(len(line_item_headers(t)))
                if any(r[c].strip() for r in item_rows) and all(is_numeric_cell(r[c]) for r in item_rows if r[c].strip())
            }
            num = lambda c: ' class="num"' if c in numeric else ""  # noqa: E731
            head = "".join(f'<th scope="col"{num(c)}>{_e(h)}</th>' for c, h in enumerate(line_item_headers(t)))
            body = "\n".join(
                "<tr>" + "".join(f"<td{num(c)}>{_e(v)}</td>" for c, v in enumerate(row)) + "</tr>"
                for row in item_rows
            )
            parts.append(
                '<div class="table-wrap" role="region" tabindex="0" aria-labelledby="line-items-caption">\n'
                f'<table>\n<caption id="line-items-caption"{self.lang}>{_e(t("line_items"))}</caption>\n'
                f"<thead><tr>{head}</tr></thead>\n<tbody>\n{body}\n</tbody>\n</table>\n</div>"
            )
        parts += self.form_sections(fields)
        parts.append("</section>")
        return "\n".join(parts)

    def form_sections(self, fields: Mapping[str, Any]) -> list[str]:
        """"Form fields" and "Checkboxes" (each only when present). A box's state is written as words
        ("Ticked" / "Not ticked"), the glyph only beside them, so it is never shown by a symbol alone."""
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

        t = self.t
        parts: list[str] = []

        def table(caption_id: str, caption: str, headers: list[str], rows: list[str]) -> str:
            head = "".join(f'<th scope="col"{self.lang}>{_e(h)}</th>' for h in headers)
            return (
                f'<div class="table-wrap" role="region" tabindex="0" aria-labelledby="{caption_id}">\n'
                f'<table>\n<caption id="{caption_id}"{self.lang}>{_e(caption)}</caption>\n'
                f"<thead><tr>{head}</tr></thead>\n<tbody>\n" + "\n".join(rows) + "\n</tbody>\n</table>\n</div>"
            )

        def page(value: int | None) -> str:
            return "" if value is None else str(value)

        if has_form_fields(fields):
            title = form_label(t, "form_fields")
            parts.append(self.heading(3, title, generated=True))
            rows = [
                f'<tr><th scope="row">{_e(r.label)}</th><td>{_e(r.value)}</td><td>{page(r.page)}</td>'
                f"<td>{_e(r.evidence)}</td></tr>"
                for r in form_rows(fields)
            ]
            parts.append(table("form-fields-caption", title, form_headers(t), rows))
        if has_checkboxes(fields):
            title = form_label(t, "checkboxes")
            parts.append(self.heading(3, title, generated=True))
            rows = []
            for r in checkbox_rows(fields):
                glyph = CHECKED_GLYPH if r.checked else UNCHECKED_GLYPH
                state = f'<span aria-hidden="true">{glyph}</span> <span{self.lang}>{_e(tick_state(r.checked, t))}</span>'
                rows.append(
                    f"<tr><td>{_e(r.group)}</td><th scope=\"row\">{_e(r.label)}</th><td>{state}</td>"
                    f"<td>{page(r.page)}</td><td{self.lang}>{_e(yes_no(r.corrected, t))}</td></tr>"
                )
            parts.append(table("checkboxes-caption", title, checkbox_headers(t, state=True), rows))
            parts.append(f'<p class="note"{self.lang}>{_e(form_label(t, "checkbox_note"))}</p>')
        return parts


    def page(self, page: Mapping[str, Any], total: int) -> str:
        number = page_label(page)
        heading = self.heading(2, self.t("page_of", n=number, total=total), generated=True, css="page-heading")
        heading_id = self.headings[-1][0]
        parts = [f'<section class="page" aria-labelledby="{heading_id}">', heading]
        elements = list(page.get("elements") or [])
        used: set[int] = set()
        table_captions: set[int] = set()
        picture_captions: set[int] = set()
        list_items: list[str] = []

        def is_caption(i: int) -> bool:
            return 0 <= i < len(elements) and elements[i].get("type") == "Caption" and bool(element_text(elements[i]).strip())

        def flush_list() -> None:
            if list_items:
                parts.append("<ul>\n" + "\n".join(f"<li>{i}</li>" for i in list_items) + "\n</ul>")
                list_items.clear()

        for index, element in enumerate(elements):
            if index in used or (page.get("page_number"), index) in self.skip:
                continue
            text = element_text(element).strip()
            if raw_type(element) == "list-item" and element.get("type") in (None, "Text") and text:
                list_items.append(self.badge(element) + _lines(text))
                continue
            flush_list()
            nxt = elements[index + 1] if index + 1 < len(elements) else None
            kind = element.get("type")
            if kind == "Table" and text:
                caption = element_text(elements[index - 1]).strip() if (index - 1) in table_captions else None
                parts.append(self.table(text, caption))
            elif kind == "Picture":
                captions = []
                if (index - 1) in picture_captions:
                    captions.append(element_text(elements[index - 1]).strip())
                if is_caption(index + 1):
                    captions.append(element_text(elements[index + 1]).strip())
                    used.add(index + 1)
                parts.append(self.figure(element, captions, number))
            elif kind == "Caption" and text and nxt is not None and nxt.get("type") == "Table" and element_text(nxt).strip():
                table_captions.add(index)  # rendered as the table's <caption>
            elif kind == "Caption" and text and nxt is not None and nxt.get("type") == "Picture":
                picture_captions.add(index)  # rendered in the picture's <figcaption>
            else:
                block = self.block(element, text)
                if block:
                    parts.append(block)
        flush_list()
        parts.append("</section>")
        return "\n".join(parts)

    def badge(self, element: Mapping[str, Any]) -> str:
        confidence = element.get("confidence")
        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and confidence < LOW_CONFIDENCE:
            return f'<span class="badge"{self.lang}>{_e(self.words["low_confidence"])}</span> '
        return ""

    def block(self, element: Mapping[str, Any], text: str) -> str | None:
        if not text:
            return None
        kind = element.get("type")
        if kind == "Title":
            return self.heading(1, " ".join(text.split()))
        if kind == "Section-header":
            return self.heading(2, " ".join(text.split()))
        if kind == "Caption":
            return f'<p class="caption">{_lines(text)}</p>'
        if kind == "Formula":
            from .mathml import formula_mathml

            readable = formula_to_readable(text)
            # MathML when the formula converts safely (alttext = the readable text); otherwise the
            # readable text with role="math" and an aria-label (an aria-label on <math> would hide the
            # MathML from screen readers that can read it, so it is only used on the fallback).
            maths = formula_mathml(text, readable)
            shown = maths or f'<p role="math" aria-label="{_e(readable)}">{_e(readable)}</p>'
            return (
                '<div class="formula">\n'
                f"{shown}\n"
                f"<details><summary{self.lang}>{_e(self.t('latex_source'))}</summary><pre><code>{_e(text)}</code></pre></details>\n"
                "</div>"
            )
        badge = self.badge(element)
        furniture = raw_type(element)
        if furniture in ("page-header", "page-footer", "footnote"):
            label = self.t(furniture.replace("-", "_"))
            return (
                f'<p class="page-furniture"><span class="furniture-label"{self.lang}>{_e(label)}:</span> '
                f"{badge}{_lines(text)}</p>"
            )
        if badge:
            return f'<p class="low-confidence">{badge}{_lines(text)}</p>'
        return f"<p>{_lines(text)}</p>"

    def table(self, latex: str, caption: str | None) -> str:
        self.tables += 1
        generated = not caption
        label = caption or self.t("table_n", n=self.tables)
        table_id = f"table-{self.tables}"
        parsed = parse_latex_table(latex)
        if parsed and parsed.width:
            return _table_html(parsed, label, table_id, self.lang if generated else "")
        return (
            f'<figure aria-labelledby="{table_id}">\n'
            f'<figcaption id="{table_id}"{self.lang}>{_e(self.t("table_not_grid", label=label))}</figcaption>\n'
            f"<pre><code>{_e(latex)}</code></pre>\n</figure>"
        )

    def figure(self, element: Mapping[str, Any], captions_text: list[str], page_number: int) -> str:
        self.figures += 1
        description = clean_text(element.get("description")).strip()
        text = element_text(element).strip()
        source = _crop_src(self.crops, element.get("image_url"))
        parts = ["<figure>"]
        if source:
            src, width, height = source
            alt = description or self.t("image_from_page", n=self.figures, p=page_number)
            parts.append(
                f'<img src="{src}" alt="{_e(alt)}"{"" if description else self.lang} '
                f'width="{width}" height="{height}" loading="lazy" decoding="async">'
            )
        else:
            unavailable = self.t("image_unavailable", n=self.figures, p=page_number)
            parts.append(f'<p class="unavailable"{self.lang}>{_e(unavailable)}</p>')
        captions = [f'<p class="caption">{_lines(c)}</p>' for c in captions_text if c]
        if description:
            captions.append(
                f'<p class="generated"><span class="generated-label"{self.lang}>{_e(self.t("image_description"))}:</span> '
                f"{_lines(description)}</p>"
            )
        if text:
            captions.append(f"<p><strong{self.lang}>{_e(self.t('text_in_image'))}:</strong> {_lines(text)}</p>")
        if captions:
            parts.append("<figcaption>\n" + "\n".join(captions) + "\n</figcaption>")
        parts.append("</figure>")
        return "\n".join(parts)


def _first_title(pages: list) -> tuple[Any, int, str] | None:
    """The document's first element when it is a Title with text: (page_number, index, text)."""
    for page in pages:
        for index, element in enumerate(page.get("elements") or []):
            text = element_text(element).strip()
            if element.get("type") == "Picture" or text:
                if element.get("type") == "Title" and text and raw_type(element) != "list-item":
                    return page.get("page_number"), index, " ".join(text.split())
                return None
    return None


def to_html(
    job: Mapping[str, Any], result: Mapping[str, Any], crops: Mapping[str, bytes], language: str = "en",
    fields: Mapping[str, Any] | None = None, style: str = "professional",
) -> str:
    t = Labels(language)
    name = document_name(job)
    pages = list(result.get("pages") or [])
    builder = _Builder(crops, t)
    words = builder.words
    title = _first_title(pages) if fields is None else None
    if title:
        builder.skip.add((title[0], title[1]))
    sections = []
    if fields is not None:
        sections.append(builder.key_information(fields))
    sections += [builder.page(page, len(pages)) for page in pages]
    body = "\n".join(sections)
    meta = [f'<span class="document-name"><span{builder.lang}>{_e(t("recognised_from", name="").strip())}</span> '
            f'{_e(name)}</span>']
    meta.append(f'<span{builder.lang}>{_e(t("pages"))}: {len(pages)}</span>')
    corrections = len(correction_records(job))
    if corrections:
        meta.append(f'<span{builder.lang}>{_e(words["corrections"].format(n=corrections))}</span>')
    warnings = [clean_text(w).strip() for w in result.get("warnings") or [] if isinstance(w, str) and w.strip()]
    notice = ""
    if warnings:
        notice = (
            f'<aside class="notice" aria-labelledby="processing-notes">\n'
            f'<h2 id="processing-notes"{builder.lang}>{_e(words["notes"])}</h2>\n<ul>\n'
            + "\n".join(f"<li>{_e(w)}</li>" for w in warnings) + "\n</ul>\n</aside>\n"
        )
    heading = title[2] if title else name
    return (
        "<!DOCTYPE html>\n"
        '<html lang="und">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="referrer" content="no-referrer">\n'
        '<meta name="generator" content="OCR Platform">\n'
        f"<title>{_e(heading if title else name)}</title>\n<style>\n{style_sheet(style)}\n</style>\n</head>\n<body>\n<main>\n"
        f'<header class="report-header">\n<p class="eyebrow"{builder.lang}>{_e(words["report"])}</p>\n'
        f'<h1 id="document-title">{_e(heading)}</h1>\n'
        f'<p class="meta">{"".join(meta)}</p>\n</header>\n'
        f"{notice}{builder.toc()}\n{body}\n</main>\n</body>\n</html>\n"
    )


def write_html(
    job: Mapping[str, Any], result: Mapping[str, Any], crops: Mapping[str, bytes], out, language: str = "en",
    fields: Mapping[str, Any] | None = None, *, style: str = "professional",
) -> None:
    out.write(to_html(job, result, crops, language, fields, style).encode("utf-8"))
