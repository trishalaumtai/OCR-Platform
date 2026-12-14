"""HTML (.html): one self-contained, semantic, responsive page.

- No scripts, no external resources: a Content-Security-Policy meta tag allows only inline styles
  and ``data:`` images. Every piece of document text is escaped.
- ``<html lang="und">``: the document's language is not known, so it is not guessed. The words the
  exporter adds itself (page headings, image labels, ...) are English or Malay, chosen per export,
  and each element holding them carries its own ``lang`` ("en" / "ms").
- Structure for screen readers: everything is inside ``<main>``; the document's file name is the
  first ``<h1>``; a ``<nav>`` table of contents links every heading when there are three or more.
  One ``<section>`` per OCR page with its own ``<h2>`` ("Page N of M"). Title -> ``<h1>``,
  Section-header -> ``<h2>``, so heading levels never skip. List items -> ``<ul>``. Page
  headers/footers/footnotes -> small text with a visible "Page header:"/"Page footer:"/"Footnote:"
  label, so they are not mistaken for body text.
- Key information (when extracted): a section before the pages with a table (caption, column
  headers with ``scope="col"``, the field name as a row header) and the line items, form fields and
  checkboxes (state as words, "Ticked"/"Not ticked", with a note that ticks can be missing).
- Tables -> ``<table>`` with a ``<caption>`` (the Caption right before it, else "Table N"), the first
  row as the header (``<th scope="col">``) and merged cells as colspan/rowspan. A table that cannot
  be read as a grid is shown as its source in ``<pre>``.
- Formulas -> MathML (``<math display="block" alttext="readable text">``, made by latex2mathml and
  rebuilt from an allow-list: see mathml.py); when that fails, readable text with ``role="math"``
  and an ``aria-label``. The LaTeX is always in a ``<details>``.
- Pictures -> ``<figure>`` with the crop embedded as a PNG ``data:`` URL (alt = the description, else a
  neutral label) and a ``<figcaption>`` holding the document's caption (the Caption directly after
  the picture, or directly before it). Generated descriptions are labelled "(generated)", styled
  differently and kept apart from the document's own text.
- No accessibility standard conformance is claimed; this is a best-effort semantic structure.
"""

from __future__ import annotations

import base64
from html import escape
from typing import Any, Mapping

from .common import (
    Labels,
    clean_text,
    document_name,
    element_text,
    formula_to_readable,
    load_crop,
    page_label,
    parse_latex_table,
    raw_type,
    ParsedTable,
)

CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"

STYLE = """
:root { color-scheme: light dark; --muted: #6b6b6b; --line: #c8c8c8; }
* { box-sizing: border-box; }
body { margin: 0; font: 1rem/1.6 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 52rem; margin: 0 auto; padding: 1rem 1.25rem 3rem; }
.document-name { color: var(--muted); font-size: .9rem; margin: 0 0 1rem; overflow-wrap: anywhere; }
section.page { border-top: 1px solid var(--line); padding-top: .5rem; margin-top: 2rem; }
.page-heading { font-size: .85rem; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }
h1 { font-size: 1.8rem; line-height: 1.25; } h2 { font-size: 1.35rem; line-height: 1.3; }
p, li { overflow-wrap: anywhere; }
.small { font-size: .8rem; color: var(--muted); }
.caption { font-style: italic; }
.table-wrap { overflow-x: auto; margin: 1rem 0; }
table { border-collapse: collapse; min-width: 50%; }
caption { text-align: left; font-style: italic; padding-bottom: .25rem; }
th, td { border: 1px solid var(--line); padding: .3rem .55rem; text-align: left; vertical-align: top; }
th { font-weight: 600; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; padding: .5rem; border: 1px solid var(--line); }
.formula { text-align: center; margin: 1rem 0; }
.formula p { font-family: "Cambria Math", "STIX Two Math", serif; font-size: 1.1rem; margin: .25rem 0; }
.formula details { font-size: .85rem; color: var(--muted); }
figure { margin: 1.25rem 0; }
figure img { max-width: 100%; height: auto; border: 1px solid var(--line); }
figcaption { font-size: .95rem; }
.generated { border-left: 3px solid var(--line); padding-left: .6rem; color: var(--muted); }
.unavailable { font-style: italic; color: var(--muted); }
.page-furniture { font-size: .8rem; color: var(--muted); }
.furniture-label { font-weight: 600; }
nav.toc { border: 1px solid var(--line); padding: .5rem 1rem; margin: 1rem 0; }
nav.toc ul { margin: .25rem 0; padding-left: 1.2rem; }
nav.toc .level-1 { font-weight: 600; } nav.toc .level-3 { margin-left: 1rem; }
section.key-information { margin: 1.5rem 0; }
th[scope="row"] { font-weight: 600; }
""".strip()


def _e(text: str) -> str:
    return escape(clean_text(text), quote=True)


def _lines(text: str) -> str:
    """Escaped text with its line breaks kept."""
    return "<br>\n".join(_e(line) for line in clean_text(text).split("\n"))


def _table_html(parsed: ParsedTable, caption: str, table_id: str, caption_lang: str = "") -> str:
    head_rows = parsed.header_rows()
    covered = parsed.covered()
    out = [
        f'<div class="table-wrap" role="region" tabindex="0" aria-labelledby="{table_id}">',
        f'<table>\n<caption id="{table_id}"{caption_lang}>{_e(caption)}</caption>',
    ]
    for r, row in enumerate(parsed.rows):
        if r == 0:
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
            if r < head_rows:
                scope = "colgroup" if colspan > 1 else "col"
                cells.append(f'<th scope="{scope}"{attrs}>{_e(text)}</th>')
            else:
                cells.append(f"<td{attrs}>{_e(text)}</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
        if r == head_rows - 1:
            out.append("</thead>")
    if len(parsed.rows) > head_rows:
        out.append("</tbody>")
    out.append("</table>\n</div>")
    return "\n".join(out)


class _Builder:
    def __init__(self, crops: Mapping[str, bytes], t: Labels) -> None:
        self.crops = crops
        self.t = t
        self.lang = f' lang="{t.lang}"'
        self.tables = 0
        self.figures = 0
        self.headings: list[tuple[str, int, str, bool]] = []  # id, level, text, is a generated label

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
        head = "".join(f'<th scope="col">{_e(h)}</th>' for h in key_headers(t))
        rows = []
        for row in key_rows(fields, t):
            cells = [
                _e(row.value),
                _e(row.normalised),
                _e(row.source),
                "" if row.page is None else str(row.page),
                _e(row.evidence),
            ]
            rows.append(f'<tr><th scope="row">{_e(row.field)}</th>' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
        parts.append(
            '<div class="table-wrap" role="region" tabindex="0" aria-labelledby="key-information-caption">\n'
            f'<table>\n<caption id="key-information-caption"{self.lang}>{_e(t("key_information"))}</caption>\n'
            f"<thead><tr>{head}</tr></thead>\n<tbody>\n" + "\n".join(rows) + "\n</tbody>\n</table>\n</div>"
        )
        if has_line_items(fields):
            parts.append(self.heading(3, t("line_items"), generated=True))
            head = "".join(f'<th scope="col">{_e(h)}</th>' for h in line_item_headers(t))
            body = "\n".join(
                "<tr>" + "".join(f"<td>{_e('' if c is None else str(c))}</td>" for c in row) + "</tr>"
                for row in line_item_rows(fields)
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
            if index in used:
                continue
            text = element_text(element).strip()
            if raw_type(element) == "list-item" and element.get("type") in (None, "Text") and text:
                list_items.append(_lines(text))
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
            elif kind == "Caption" and text and nxt is not None and nxt.get("type") == "Table":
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
        furniture = raw_type(element)
        if furniture in ("page-header", "page-footer", "footnote"):
            label = self.t(furniture.replace("-", "_"))
            return (
                f'<p class="page-furniture"><span class="furniture-label"{self.lang}>{_e(label)}:</span> '
                f"{_lines(text)}</p>"
            )
        return f"<p>{_lines(text)}</p>"

    def table(self, latex: str, caption: str | None) -> str:
        self.tables += 1
        generated = not caption
        label = caption or self.t("table_n", n=self.tables)
        table_id = f"table-{self.tables}"
        parsed = parse_latex_table(latex)
        if parsed:
            return _table_html(parsed, label, table_id, self.lang if generated else "")
        return (
            f'<figure aria-labelledby="{table_id}">\n'
            f'<figcaption id="{table_id}">{_e(self.t("table_not_grid", label=label))}</figcaption>\n'
            f"<pre><code>{_e(latex)}</code></pre>\n</figure>"
        )

    def figure(self, element: Mapping[str, Any], captions_text: list[str], page_number: int) -> str:
        self.figures += 1
        description = clean_text(element.get("description")).strip()
        text = element_text(element).strip()
        crop = load_crop(self.crops, element.get("image_url"))
        parts = ["<figure>"]
        if crop:
            data = base64.b64encode(crop.png).decode("ascii")
            alt = description or self.t("image_from_page", n=self.figures, p=page_number)
            parts.append(
                f'<img src="data:image/png;base64,{data}" alt="{_e(alt)}"{"" if description else self.lang} '
                f'width="{crop.width}" height="{crop.height}">'
            )
        else:
            unavailable = self.t("image_unavailable", n=self.figures, p=page_number)
            parts.append(f'<p class="unavailable"{self.lang}>{_e(unavailable)}</p>')
        captions = [f'<p class="caption">{_lines(c)}</p>' for c in captions_text if c]
        if description:
            captions.append(
                f'<p class="generated"><strong{self.lang}>{_e(self.t("image_description"))}:</strong> '
                f"{_lines(description)}</p>"
            )
        if text:
            captions.append(f"<p><strong{self.lang}>{_e(self.t('text_in_image'))}:</strong> {_lines(text)}</p>")
        if captions:
            parts.append("<figcaption>\n" + "\n".join(captions) + "\n</figcaption>")
        parts.append("</figure>")
        return "\n".join(parts)


def to_html(
    job: Mapping[str, Any], result: Mapping[str, Any], crops: Mapping[str, bytes], language: str = "en",
    fields: Mapping[str, Any] | None = None,
) -> str:
    t = Labels(language)
    name = document_name(job)
    pages = list(result.get("pages") or [])
    builder = _Builder(crops, t)
    sections = []
    if fields is not None:
        sections.append(builder.key_information(fields))
    sections += [builder.page(page, len(pages)) for page in pages]
    body = "\n".join(sections)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="und">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="generator" content="OCR Platform">\n'
        f"<title>{_e(name)}</title>\n<style>\n{STYLE}\n</style>\n</head>\n<body>\n<main>\n"
        f'<header>\n<p class="document-name"{builder.lang}>{_e(t("recognised_from", name="").strip())}</p>\n'
        f'<h1 id="document-title">{_e(name)}</h1>\n</header>\n'
        f"{builder.toc()}\n{body}\n</main>\n</body>\n</html>\n"
    )


def write_html(
    job: Mapping[str, Any], result: Mapping[str, Any], crops: Mapping[str, bytes], out, language: str = "en",
    fields: Mapping[str, Any] | None = None,
) -> None:
    out.write(to_html(job, result, crops, language, fields).encode("utf-8"))
