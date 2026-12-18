"""Markdown (.md, CommonMark + GitHub tables; a .zip with an ``images/`` folder when pictures are
embedded).

- Headings never skip a level: Title -> ``#`` and Section-header -> ``##``; a document without
  a Title has its Section-headers as ``#``. The key-information section (first in the file) is
  ``##`` with ``###`` parts, as before; it is followed by a rule and the document's own headings.
- Paragraphs are separated by a blank line; line breaks inside an element are kept as hard
  breaks (a trailing ``\\``); runs of empty lines become one paragraph break.
- Bold and italic: the OCR's inline markup (``**bold**``, ``_italic_``, ``<b>``, ``<i>`` ...) is
  turned into Markdown ``**bold**`` / ``*italic*`` in paragraphs and list items. Headings, captions
  (italic) and table cells are written as plain text (``common.element_text`` and the table reader
  strip the markup there). Underline, superscript and subscript markup is dropped (text kept).
- Lists: consecutive list items (``raw_type`` list-item) form one list: ``- item``, or ``1. item``
  when the item starts with its own number; a leading "•" / "-" bullet in the text is dropped.
- Tables: always a pipe table, so every Markdown viewer shows it (first row = header; ``|`` and
  ``\\`` and other Markdown characters escaped in cells). A grid with merged cells
  (``\\multicolumn`` / ``\\multirow``) is flattened: its header rows become one header row, a
  spanning header repeated over its columns and stacked headers joined ("Company 2024 RM'000");
  a merged data cell keeps its text in its first cell. No raw HTML tables: many viewers hide them.
  A table that cannot be read as a grid -> its LaTeX in a fenced code block.
- Formulas: the LaTeX source, ``$...$`` for an inline formula (``\\( \\)``) and a ``$$`` block for a
  display formula (``\\[ \\]``). ``<`` / ``>`` become ``\\lt`` / ``\\gt`` and ``$`` is escaped, so a
  formula can never turn into HTML or end its maths early in a viewer without maths support. A
  formula outside the LaTeX export's allow-list (latex.is_safe_formula) is a ``latex`` code block.
- Pictures: with crops, the export is a ZIP holding ``<name>-ocr.md`` and ``images/page_001_
  figure_001.png`` ... (the same names as the LaTeX and Images exports); the picture is ``![alt](images/...)`` (alt = the document's caption, else
  the generated description, else "Image N from page P"), followed by a blockquote labelled
  "Image description (generated)" and the text read inside the image. Without crops it is a plain
  .md and the picture is only that blockquote. Paths are always relative; no stored or service
  path ever appears.
- Safety: every piece of OCR text is escaped (``\\ ` * _ [ ] < > | ~ $``, entity-like ``&``, and
  block markers at a line start: ``#``, list numbers, ``-``/``+``/``=`` lines), so OCR text can never
  become a link, an image, raw HTML or a heading. Leading indentation is removed (no accidental
  code blocks).
- Pages are separated by a horizontal rule (``---``).
- Key information (when extracted) comes first: field table, then line items, form fields and
  checkboxes ("☒ Ticked" / "☐ Not ticked": glyph and words), followed by a rule.
"""

from __future__ import annotations

import re
import zipfile
from typing import Any, Mapping

from .images import figure_stem
from .latex import is_safe_formula
from .common import (
    Labels,
    clean_text,
    element_text,
    load_crop,
    page_label,
    parse_latex_table,
    raw_type,
    strip_formula_delimiters,
)

# ── Escaping ────────────────────────────────────────────────────────────────

# Characters that start Markdown/HTML constructs anywhere in a line. "_" inside a word
# (snake_case) cannot start emphasis in CommonMark, so it is left alone.
_INLINE = re.compile(r"[\\`*\[\]<>|~$]|&(?=#?\w+;)|(?<![^\W_])_|_(?![^\W_])")
_ORDERED = re.compile(r"^(\d{1,9})([.)])(?=\s|$)")
_BOLD, _ITALIC = "", ""  # placeholders while escaping (removed from the input first)


def escape_inline(text: str) -> str:
    """OCR text -> Markdown that shows exactly that text (no links, HTML, emphasis or code)."""
    return _INLINE.sub(lambda m: "\\" + m.group(0), text)


def _escape_line_start(line: str, *, keep_number: bool = False) -> str:
    """Neutralises block syntax at the start of an already inline-escaped line. ``keep_number``:
    a block that starts with "1." / "2)" may stay an ordered list (it renders with that number,
    so nothing is lost); inside a paragraph the number is escaped (it would break the paragraph)."""
    line = line.lstrip()
    if not line or line[0] in (_BOLD, _ITALIC):
        return line
    if line[0] == "#":
        return "\\" + line
    if line[0] in "-+" and (len(line) == 1 or line[1].isspace() or re.fullmatch(r"[-\s]+", line)):
        return "\\" + line
    if re.fullmatch(r"=+\s*", line):
        return "\\" + line
    if keep_number and re.match(r"\d{1,9}[.)]\s+\S", line):
        return line
    return _ORDERED.sub(lambda m: f"{m.group(1)}\\{m.group(2)}", line)


def _paragraphs(text: str) -> str:
    """Escaped text: lines kept as hard breaks, empty-line runs as one paragraph break."""
    paragraphs: list[list[str]] = [[]]
    for raw in text.split("\n"):
        line = _escape_line_start(raw.strip(), keep_number=not paragraphs[-1])
        if line:
            paragraphs[-1].append(line)
        elif paragraphs[-1]:
            paragraphs.append([])
    return "\n\n".join("\\\n".join(p) for p in paragraphs if p)


def _one_line(text: str) -> str:
    return escape_inline(" ".join(text.split()))


# ── Inline markup (bold / italic) ───────────────────────────────────────────
# Same conservative rules as common.strip_inline_markup (paired markers around non-space text,
# never inside words, never escaped), but the markers become placeholders instead of vanishing.
_TAG = re.compile(r"<(/?)(b|strong|i|em|u|sup|sub)\s*>", re.IGNORECASE)
_UNDERSCORE_ITALIC = re.compile(r"(?<![\w\\])_(?=[^\s_])([^_\n]*?[^\s_\\])_(?![A-Za-z0-9])")
_DOUBLE_STAR = re.compile(r"\*\*(?=[^\s*])([^\n]*?[^\s*\\])\*\*")
_DOUBLE_UNDERSCORE = re.compile(r"(?<![\w\\])__(?=[^\s_])([^\n]*?[^\s_\\])__(?!\w)")
_STAR_ITALIC = re.compile(r"(?<![\w*\\])\*(?=[^\s*])([^*\n]*?[^\s*\\])\*(?![\w*])")
_TRAILING_UNDERSCORE = re.compile(r"(?<=[^\s_\\])_$", re.MULTILINE)


def _tag(match: re.Match) -> str:
    name = match.group(2).lower()
    return _BOLD if name in ("b", "strong") else _ITALIC if name in ("i", "em") else ""


def rich_text(raw: Any) -> str:
    """The element's own text as Markdown: escaped, with its bold/italic markup kept."""
    text = clean_text(raw).replace(_BOLD, "").replace(_ITALIC, "")
    before = text
    if any(mark in text for mark in ("*", "_", "<")):
        text = _TAG.sub(_tag, text)
        text = _UNDERSCORE_ITALIC.sub(_ITALIC + r"\1" + _ITALIC, text)
        for _ in range(3):  # nested: ***x***, **_x_**
            changed = _DOUBLE_STAR.sub(_BOLD + r"\1" + _BOLD, text)
            changed = _DOUBLE_UNDERSCORE.sub(_BOLD + r"\1" + _BOLD, changed)
            changed = _STAR_ITALIC.sub(_ITALIC + r"\1" + _ITALIC, changed)
            if changed == text:
                break
            text = changed
        if text != before:
            text = _TRAILING_UNDERSCORE.sub("", text)
    out = _paragraphs(escape_inline(text.strip()))
    for mark, markdown in ((_BOLD, "**"), (_ITALIC, "*")):
        # Unpaired (an unclosed <b>) or empty markers are dropped rather than shown as "**".
        out = out.replace(mark + mark, "")
        if out.count(mark) % 2 or any(part.count(mark) % 2 for part in out.split("\n\n")):
            out = out.replace(mark, "")
        out = out.replace(mark, markdown)
    return out


# ── Blocks ──────────────────────────────────────────────────────────────────


def _pipe_table(rows: list[list[str]]) -> str:
    width = max(len(r) for r in rows)

    def line(cells: list[str]) -> str:
        cells = cells + [""] * (width - len(cells))
        return "| " + " | ".join(_one_line(c) or " " for c in cells) + " |"

    header, *body = rows
    return "\n".join([line(header), "| " + " | ".join(["---"] * width) + " |", *(line(r) for r in body)])


def _merged_pipe_table(parsed) -> str:
    """A table with merged cells as a plain pipe table, so every Markdown viewer shows it (many do
    not display raw HTML tables). The header rows become one header row: a spanning header's text
    is repeated over each column it covers, and stacked header texts are joined ("Company" over
    "2024 RM'000" -> "Company 2024 RM'000"). In data rows a merged cell's text stays in its first
    cell and the cells it covered are empty (as in the CSV export: never repeated values)."""
    rows, width = parsed.rows, parsed.width
    head = max(1, parsed.header_rows())

    def header_text(r: int, c: int) -> str:
        for r0, c0, r1, c1 in parsed.merges:
            if r0 <= r <= r1 and c0 <= c <= c1:
                return rows[r0][c0] if c0 < len(rows[r0]) else ""
        return rows[r][c] if c < len(rows[r]) else ""

    header = []
    for c in range(width):
        parts: list[str] = []
        for r in range(min(head, len(rows))):
            text = " ".join(header_text(r, c).split())
            if text and (not parts or parts[-1] != text):
                parts.append(text)
        header.append(" ".join(parts))
    return _pipe_table([header, *rows[head:]])


def _code_block(text: str, info: str = "") -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{info}\n{text}\n{fence}"


def _safe_latex(latex: str) -> str:
    latex = latex.replace("<", "\\lt ").replace(">", "\\gt ").replace("](", "] (")
    latex = re.sub(r"(?<!\\)\$", r"\\$", latex)
    return "\n".join(line for line in latex.split("\n") if line.strip())


def formula_markdown(text: str) -> str | None:
    source = strip_formula_delimiters(text).strip()
    if not source:
        return None
    # The same allow-list as the LaTeX export: a formula with commands a maths renderer might act
    # on (\\input, \\href, ...) is shown as its source in a code block, never as live maths.
    if not is_safe_formula(source):
        return _code_block(source, "latex")
    latex = _safe_latex(source)
    if re.match(r"\s*\\\(", text):
        return f"${' '.join(latex.split())}$"
    return f"$$\n{latex}\n$$"


def table_markdown(text: str) -> str | None:
    if not text:
        return None
    parsed = parse_latex_table(text)
    if parsed and parsed.rows:
        return _merged_pipe_table(parsed) if parsed.merges else _pipe_table(parsed.rows)
    return _code_block(text, "latex")


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def picture_markdown(element: Mapping[str, Any], t: Labels, image: tuple[str, str] | None = None) -> str:
    """``image`` = (relative path, alt text) when the picture is embedded."""
    description = " ".join(clean_text(element.get("description")).split())
    text = element_text(element).strip()
    notes = []
    if description:
        notes.append(f"**{t('image_description')}:** {escape_inline(description)}")
    elif not image:
        notes.append(f"**{t('image_no_description')}**")
    if text:
        notes += ["", f"**{t('text_in_image')}:** {_paragraphs(escape_inline(text))}"]
    parts = [f"![{_one_line(image[1])}]({image[0]})"] if image else []
    if notes:
        parts.append(_quote("\n".join(notes)))
    return "\n\n".join(parts)


def _list_item(element: Mapping[str, Any]) -> str | None:
    text = rich_text(element.get("text")).replace("\\\n", " ").replace("\n\n", " ")
    if not text:
        return None
    number = re.match(r"^(\d{1,9})\\?([.)])\s+", text)
    if number:
        return f"{number.group(1)}{number.group(2)} {text[number.end():]}"
    text = re.sub(r"^(?:[•·▪‣◦–—]|\\?[-+*])\s+", "", text)
    return f"- {text}"


def element_markdown(element: Mapping[str, Any], t: Labels | None = None, *, section: str = "##",
                     image: tuple[str, str] | None = None) -> str | None:
    t = t or Labels()
    text = element_text(element).strip()
    kind = element.get("type")
    if kind == "Picture":
        return picture_markdown(element, t, image)
    if not text:
        return None
    if kind == "Title":
        return "# " + _one_line(text).replace("#", "\\#")
    if kind == "Section-header":
        return f"{section} " + _one_line(text).replace("#", "\\#")
    if kind == "Caption":
        lines = [_escape_line_start(escape_inline(line.strip())) for line in text.split("\n") if line.strip()]
        return "*" + "\\\n".join(lines) + "*"
    if kind == "Formula":
        return formula_markdown(text)
    if kind == "Table":
        return table_markdown(text)
    if raw_type(element) == "list-item" and kind in (None, "Text"):
        return _list_item(element)
    return rich_text(element.get("text")) or None


# ── Key information ─────────────────────────────────────────────────────────


def _cell(text: Any) -> str:
    return " ".join(clean_text("" if text is None else text).split())


def key_information_markdown(fields: Mapping[str, Any], t: Labels, level: int = 2) -> str:
    from .fields_export import (
        category_label,
        has_line_items,
        key_headers,
        key_rows,
        line_item_headers,
        line_item_rows,
    )

    parts = [f"{'#' * level} {escape_inline(t('key_information'))}",
             f"*{escape_inline(t('document_type') + ': ' + _cell(category_label(fields, t)))}*"]
    rows = [[r.field, r.value, r.normalised, r.source, r.page, r.evidence] for r in key_rows(fields, t)]
    parts.append(_pipe_table([key_headers(t)] + [[_cell(c) for c in row] for row in rows]))
    if has_line_items(fields):
        parts.append(f"{'#' * (level + 1)} {escape_inline(t('line_items'))}")
        parts.append(_pipe_table([line_item_headers(t)] + [[_cell(c) for c in row] for row in line_item_rows(fields)]))
    parts += form_markdown(fields, t, level + 1)
    return "\n\n".join(parts)


def form_markdown(fields: Mapping[str, Any], t: Labels, level: int = 3) -> list[str]:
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
        parts.append(f"{'#' * level} {escape_inline(form_label(t, 'form_fields'))}")
        rows = [[r.label, r.value, r.page, r.evidence] for r in form_rows(fields)]
        parts.append(_pipe_table([form_headers(t)] + [[_cell(c) for c in row] for row in rows]))
    if has_checkboxes(fields):
        parts.append(f"{'#' * level} {escape_inline(form_label(t, 'checkboxes'))}")
        rows = [
            [r.group, r.label, f"{CHECKED_GLYPH if r.checked else UNCHECKED_GLYPH} {tick_state(r.checked, t)}", r.page,
             yes_no(r.corrected, t)]
            for r in checkbox_rows(fields)
        ]
        parts.append(_pipe_table([checkbox_headers(t, state=True)] + [[_cell(c) for c in row] for row in rows]))
        parts.append(f"*{escape_inline(form_label(t, 'checkbox_note'))}*")
    return parts


# ── Document ────────────────────────────────────────────────────────────────


def _caption_for(elements: list, index: int) -> str:
    for i in (index + 1, index - 1):
        if 0 <= i < len(elements) and elements[i].get("type") == "Caption":
            caption = element_text(elements[i]).strip()
            if caption:
                return caption
    return ""


def render_markdown(result: Mapping[str, Any], language: str = "en", fields: Mapping[str, Any] | None = None,
                    crops: Mapping[str, bytes] | None = None) -> tuple[str, list[tuple[str, bytes]]]:
    """(Markdown text, [(relative image path, PNG bytes)]): images only for pictures with a crop."""
    t = Labels(language)
    pages = list(result.get("pages") or [])
    has_title = any(
        e.get("type") == "Title" and element_text(e).strip() for p in pages for e in p.get("elements") or []
    )
    section = "##" if has_title else "#"
    images: list[tuple[str, bytes]] = []
    blocks_by_page = []
    for page in pages:
        elements = list(page.get("elements") or [])
        blocks: list[str] = []
        items: list[str] = []
        figure = 0
        for index, element in enumerate(elements):
            image = None
            if element.get("type") == "Picture":
                figure += 1
                figure = element.get("_figure") or figure  # numbered before icons/logos were left out
                crop = load_crop(crops or {}, element.get("image_url")) if crops else None
                if crop:
                    path = f"images/{figure_stem(page_label(page), figure)}.png"  # as in the other exports
                    images.append((path, crop.png))
                    description = " ".join(clean_text(element.get("description")).split())
                    alt = (_caption_for(elements, index) or description
                           or t("image_from_page", n=figure, p=page_label(page)))
                    image = (path, alt)
            block = element_markdown(element, t, section=section, image=image)
            is_item = raw_type(element) == "list-item" and element.get("type") in (None, "Text")
            if block and is_item:
                items.append(block)
                continue
            if items:
                blocks.append("\n".join(items))
                items = []
            if block:
                blocks.append(block)
        if items:
            blocks.append("\n".join(items))
        if blocks:
            blocks_by_page.append("\n\n".join(blocks))
    if fields is not None:
        blocks_by_page.insert(0, key_information_markdown(fields, t))
    text = "\n\n---\n\n".join(blocks_by_page) + "\n" if blocks_by_page else ""
    return text, images


def to_markdown(result: Mapping[str, Any], language: str = "en", fields: Mapping[str, Any] | None = None) -> str:
    """The Markdown text without embedded images (pictures as their description blockquote)."""
    return render_markdown(result, language, fields)[0]


def write_md(result: Mapping[str, Any], out, language: str = "en", fields: Mapping[str, Any] | None = None,
             crops: Mapping[str, bytes] | None = None, md_name: str = "document.md") -> bool:
    """Writes a .md, or a ZIP (``md_name`` + ``images/``) when a picture has a crop. True for a ZIP."""
    text, images = render_markdown(result, language, fields, crops)
    if not images:
        out.write(text.encode("utf-8"))
        return False
    def entry(name: str, compress: int) -> zipfile.ZipInfo:
        info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))  # same input, same bytes
        info.compress_type = compress
        return info

    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(entry(md_name, zipfile.ZIP_DEFLATED), text.encode("utf-8"))
        for path, data in images:
            archive.writestr(entry(path, zipfile.ZIP_STORED), data)  # PNG is already compressed
    return True
