"""Markdown (.md), as the review page's former browser export did.

- Title -> ``#``, Section-header -> ``##``, Caption -> italic, list items -> ``-`` bullets.
- Formulas -> a ``$$ ... $$`` block with the LaTeX (Markdown viewers with maths support render it).
- Tables -> pipe tables with ``|`` escaped in cells; the first row is the header.
- **Complex-table fallback:** a table that cannot be read as a simple grid -- including any table
  with merged cells (``\\multicolumn`` / ``\\multirow``), which a pipe table cannot express -- is
  written as its original LaTeX inside a fenced ``latex`` code block, so nothing is silently lost
  or mis-aligned.
- Pictures -> a blockquote clearly labelled as a generated image description, plus any text that
  was read inside the image. The image itself is not embedded. Labels are English or Malay.
- Pages are separated by a horizontal rule (``---``).
- When key information was extracted, a "Key information" section (pipe table: field, value,
  normalised, source, page, evidence; then the line items, form fields and checkboxes) comes first,
  followed by a rule. Checkboxes are written as "☒ Ticked" / "☐ Not ticked" (glyph and words).
"""

from __future__ import annotations

from typing import Any, Mapping

from .common import Labels, clean_text, element_text, parse_latex_table, raw_type, strip_formula_delimiters


def _pipe_table(rows: list[list[str]]) -> str:
    def line(cells: list[str]) -> str:
        return "| " + " | ".join(c.replace("\\", "\\\\").replace("|", "\\|") or " " for c in cells) + " |"

    header, *body = rows
    return "\n".join([line(header), line(["---"] * len(header)), *(line(r) for r in body)])


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def element_markdown(element: Mapping[str, Any], t: Labels | None = None) -> str | None:
    t = t or Labels()
    text = element_text(element).strip()
    kind = element.get("type")
    if kind == "Title":
        return f"# {' '.join(text.split())}" if text else None
    if kind == "Section-header":
        return f"## {' '.join(text.split())}" if text else None
    if kind == "Caption":
        return f"*{text}*" if text else None
    if kind == "Formula":
        return f"$$\n{strip_formula_delimiters(text)}\n$$" if text else None
    if kind == "Table":
        parsed = parse_latex_table(text) if text else None
        if parsed and not parsed.merges:
            return _pipe_table(parsed.rows)
        return f"```latex\n{text}\n```" if text else None
    if kind == "Picture":
        description = clean_text(element.get("description")).strip()
        head = (
            f"**{t('image_description')}:** {description}"
            if description
            else f"**{t('image_no_description')}**"
        )
        parts = [head]
        if text:
            parts += ["", f"**{t('text_in_image')}:** {text}"]
        return _quote("\n".join(parts))
    if not text:
        return None
    return f"- {text}" if raw_type(element) == "list-item" else text


def _cell(text: Any) -> str:
    return " ".join(clean_text("" if text is None else text).split())


def key_information_markdown(fields: Mapping[str, Any], t: Labels) -> str:
    from .fields_export import (
        category_label,
        has_line_items,
        key_headers,
        key_rows,
        line_item_headers,
        line_item_rows,
    )

    parts = [f"## {t('key_information')}", f"*{t('document_type')}: {category_label(fields, t)}*"]
    rows = [[r.field, r.value, r.normalised, r.source, r.page, r.evidence] for r in key_rows(fields, t)]
    parts.append(_pipe_table([key_headers(t)] + [[_cell(c) for c in row] for row in rows]))
    if has_line_items(fields):
        parts.append(f"### {t('line_items')}")
        parts.append(_pipe_table([line_item_headers(t)] + [[_cell(c) for c in row] for row in line_item_rows(fields)]))
    parts += form_markdown(fields, t)
    return "\n\n".join(parts)


def form_markdown(fields: Mapping[str, Any], t: Labels) -> list[str]:
    """The "Form fields" and "Checkboxes" sections (each only when present)."""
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

    parts: list[str] = []
    if has_form_fields(fields):
        parts.append(f"### {form_label(t, 'form_fields')}")
        rows = [[r.label, r.value, r.page, r.evidence] for r in form_rows(fields)]
        parts.append(_pipe_table([form_headers(t)] + [[_cell(c) for c in row] for row in rows]))
    if has_checkboxes(fields):
        parts.append(f"### {form_label(t, 'checkboxes')}")
        rows = [
            [r.group, r.label, f"{CHECKED_GLYPH if r.checked else UNCHECKED_GLYPH} {tick_state(r.checked, t)}", r.page,
             yes_no(r.corrected, t)]
            for r in checkbox_rows(fields)
        ]
        parts.append(_pipe_table([checkbox_headers(t, state=True)] + [[_cell(c) for c in row] for row in rows]))
        parts.append(f"*{form_label(t, 'checkbox_note')}*")
    return parts


def to_markdown(result: Mapping[str, Any], language: str = "en", fields: Mapping[str, Any] | None = None) -> str:
    t = Labels(language)
    pages = []
    for page in result.get("pages") or []:
        blocks = [b for b in (element_markdown(e, t) for e in page.get("elements") or []) if b]
        if blocks:
            pages.append("\n\n".join(blocks))
    if fields is not None:
        pages.insert(0, key_information_markdown(fields, t))
    return "\n\n---\n\n".join(pages) + "\n" if pages else ""


def write_md(result: Mapping[str, Any], out, language: str = "en", fields: Mapping[str, Any] | None = None) -> None:
    out.write(to_markdown(result, language, fields).encode("utf-8"))
