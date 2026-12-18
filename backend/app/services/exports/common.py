"""Shared helpers for the exporters: corrections, names, tables, formulas, boxes and safe text.

Everything here is pure: it reads the stored job body and returns new values. The job is never
mutated (corrections are applied to a deep copy), and nothing here logs document content or names.
"""

from __future__ import annotations

import copy
import io
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterator, Mapping

# ── Errors ──────────────────────────────────────────────────────────────────


class ExportUnavailable(Exception):
    """The requested export cannot be made from this job. ``reason`` is a stable code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ── Safe text ───────────────────────────────────────────────────────────────

# Characters XML 1.0 forbids (Word, Excel and HTML files are XML or close to it): C0 controls
# other than tab/newline/CR, lone surrogates and the two non-characters U+FFFE/U+FFFF.
_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def clean_text(value: Any) -> str:
    """Text safe for any output: a string, CRLF/CR normalised to LF, XML-illegal characters removed."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _XML_ILLEGAL.sub("", text)


# ── Inline markup ───────────────────────────────────────────────────────────
# The OCR service passes through the inline markup nemotron-parse writes (contract: "Inline markup
# nemotron-parse emits (**bold**, <sup>) passes through"), e.g. "**TAX INVOICE**" or
# "_**Total:**_**RM 45.00**_". Text elements and table cells are plain text everywhere in this
# platform, so the markers are removed when the text is read. Conservative on purpose: only paired
# markers around non-space text, never inside words (snake_case), never escaped (\_), never in
# formulas (the caller skips them). The frontend does the same (utils/inlineMarkup.ts).
_MARKUP_TAGS = re.compile(r"</?(?:b|i|u|em|strong|sup|sub)\s*>", re.IGNORECASE)
_UNDERSCORE_ITALIC = re.compile(r"(?<![\w\\])_(?=[^\s_])([^_\n]*?[^\s_\\])_(?![A-Za-z0-9])")
_DOUBLE_STAR = re.compile(r"\*\*(?=[^\s*])([^\n]*?[^\s*\\])\*\*")
_DOUBLE_UNDERSCORE = re.compile(r"(?<![\w\\])__(?=[^\s_])([^\n]*?[^\s_\\])__(?!\w)")
_STAR_ITALIC = re.compile(r"(?<![\w*\\])\*(?=[^\s*])([^*\n]*?[^\s*\\])\*(?![\w*])")
_TRAILING_UNDERSCORE = re.compile(r"(?<=[^\s_\\])_$", re.MULTILINE)
# Nothing but bold stars: the OCR marks a blank table cell bold ("**") next to a bold section
# heading. Read as an empty cell. A single "*" (a footnote mark) and underscores (a form's
# "______" fill-in line) are real content and stay.
_ONLY_MARKERS = re.compile(r"\s*\*\*[*\s]*")


def strip_inline_markup(text: str) -> str:
    """"**TAX INVOICE**" -> "TAX INVOICE"; "_**Total:**_**RM 45.00**_" -> "Total:RM 45.00"."""
    if not any(mark in text for mark in ("*", "_", "<")):
        return text
    before = text
    text = _MARKUP_TAGS.sub("", text)
    text = _UNDERSCORE_ITALIC.sub(r"\1", text)
    for _ in range(3):  # nested: ***x***, **_x_**
        changed = _DOUBLE_STAR.sub(r"\1", text)
        changed = _DOUBLE_UNDERSCORE.sub(r"\1", changed)
        changed = _STAR_ITALIC.sub(r"\1", changed)
        if changed == text:
            break
        text = changed
    if text != before:  # a stray closing "_" left over from the markers just removed
        text = _TRAILING_UNDERSCORE.sub("", text)
    if _ONLY_MARKERS.fullmatch(text):  # "**", "****", "** **": bold around nothing (a blank cell)
        return ""
    return text


# ── Result access and corrections ───────────────────────────────────────────


def _result_of(job: Mapping[str, Any]) -> dict:
    result = job.get("result")
    return result if isinstance(result, dict) else {}


def _pages_sorted(result: Mapping[str, Any]) -> list[dict]:
    pages = [p for p in (result.get("pages") or []) if isinstance(p, dict)]
    return sorted(pages, key=lambda p: p.get("page_number") if isinstance(p.get("page_number"), int) else 0)


def _valid_corrections(job: Mapping[str, Any]) -> dict[tuple[int, int], str]:
    raw = job.get("corrections")
    out: dict[tuple[int, int], str] = {}
    if not isinstance(raw, Mapping):
        return out
    for key, text in raw.items():
        match = re.fullmatch(r"(\d{1,6}):(\d{1,6})", str(key))
        if match and isinstance(text, str):
            out[(int(match.group(1)), int(match.group(2)))] = text
    return out


def reviewed_result(job: Mapping[str, Any]) -> dict:
    """A deep copy of the job's OCR result with every correction applied ("page:element" keys,
    page = the page's zero-based ``page_number``, element = its zero-based index on the page).
    Pages come back in page order. The job itself is never changed."""
    result = copy.deepcopy(_result_of(job))
    result["pages"] = _pages_sorted(result)
    corrections = _valid_corrections(job)
    for page in result["pages"]:
        elements = page.get("elements")
        if not isinstance(elements, list):
            page["elements"] = []
            continue
        page["elements"] = [e for e in elements if isinstance(e, dict)]
        for index, element in enumerate(page["elements"]):
            key = (page.get("page_number"), index)
            if key in corrections:
                element["text"] = corrections[key]
    return result


def correction_records(job: Mapping[str, Any]) -> list[dict]:
    """Audit list: every correction that matches an element, with the OCR's original text.
    ``page`` is one-based (for people); ``element`` is the zero-based index on that page, as in the
    stored "page:element" key."""
    result = _result_of(job)
    pages = {p.get("page_number"): p for p in _pages_sorted(result)}
    records = []
    for (page_number, index), corrected in sorted(_valid_corrections(job).items()):
        page = pages.get(page_number)
        elements = (page or {}).get("elements") or []
        if index >= len(elements) or not isinstance(elements[index], dict):
            continue
        element = elements[index]
        records.append(
            {
                "page": page_number + 1,
                "element": index,
                "type": element.get("type"),
                "original": element.get("text") or "",
                "corrected": corrected,
            }
        )
    return records


def iter_elements(result: Mapping[str, Any]) -> Iterator[tuple[dict, int, dict]]:
    """(page, index, element) in page and reading order."""
    for page in result.get("pages") or []:
        for index, element in enumerate(page.get("elements") or []):
            yield page, index, element


def page_label(page: Mapping[str, Any]) -> int:
    """One-based page number for people."""
    number = page.get("page_number")
    return (number if isinstance(number, int) else 0) + 1


def raw_type(element: Mapping[str, Any]) -> str:
    return str(element.get("raw_type") or "").lower()


def element_text(element: Mapping[str, Any]) -> str:
    """The element's text as plain text. Formulas and tables keep their LaTeX as is (table cells are
    cleaned when parsed, in ``_unescape_cell``)."""
    text = clean_text(element.get("text"))
    return text if element.get("type") in ("Formula", "Table") else strip_inline_markup(text)


# ── Names ───────────────────────────────────────────────────────────────────


def document_name(job: Mapping[str, Any]) -> str:
    file = job.get("file") if isinstance(job.get("file"), Mapping) else {}
    name = file.get("name") or _result_of(job).get("document_name") or "document"
    return clean_text(name)


def safe_base(name: str) -> str:
    """"Invoice March.pdf" -> "Invoice March"; anything but letters, digits, _ - and space -> "_"."""
    base = re.sub(r"\.[^.]+$", "", name)
    base = re.sub(r"[^\w\- ]+", "_", base).strip()
    base = base[:100].strip()
    return base or "document"


# ── Formulas ────────────────────────────────────────────────────────────────


def strip_formula_delimiters(latex: str) -> str:
    """Removes the \\( \\) or \\[ \\] delimiters around a formula."""
    text = re.sub(r"^\s*\\[(\[]\s*", "", latex)
    return re.sub(r"\s*\\[)\]]\s*$", "", text)


_SYMBOLS = {
    "pm": "±", "mp": "∓", "times": "×", "cdot": "·", "div": "÷", "leq": "≤", "le": "≤",
    "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡", "infty": "∞",
    "sum": "∑", "prod": "∏", "int": "∫", "partial": "∂", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "Rightarrow": "⇒", "in": "∈", "alpha": "α", "beta": "β", "gamma": "γ",
    "delta": "δ", "Delta": "Δ", "epsilon": "ε", "theta": "θ", "lambda": "λ", "mu": "μ",
    "pi": "π", "sigma": "σ", "Sigma": "Σ", "phi": "φ", "omega": "ω", "Omega": "Ω",
    "degree": "°", "circ": "°",
}
_SUPERSCRIPTS = dict(zip("0123456789+-=in", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼ⁱⁿ"))
_SUBSCRIPTS = dict(zip("0123456789+-=aeijkmnotx", "₀₁₂₃₄₅₆₇₈₉₊₋₌ₐₑᵢⱼₖₘₙₒₜₓ"))
_FUNCTIONS = {"sin", "cos", "tan", "log", "ln", "exp", "lim", "max", "min"}


def _read_group(s: str, start: int) -> tuple[str, int] | None:
    """``{...}`` starting at ``start`` (which must be "{"), nesting honoured -> (content, end)."""
    if start >= len(s) or s[start] != "{":
        return None
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return s[start + 1 : i], i + 1
    return None


def _bracket(text: str) -> str:
    return text if re.fullmatch(r"\d+(\.\d+)?|[a-zA-Z]", text) else f"({text})"


def _script(text: str, mapping: dict[str, str], fallback: str) -> str:
    if all(c in mapping for c in text):
        return "".join(mapping[c] for c in text)
    return f"{fallback}{_bracket(text)}"


def _convert(s: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\":
            match = re.match(r"[a-zA-Z]+", s[i + 1 :])
            if not match:
                nxt = s[i + 1] if i + 1 < len(s) else ""
                out.append(nxt if nxt in "{}%$&#_" and nxt else " " if nxt in (",", ";") and nxt else "")
                i += 2
                continue
            name = match.group(0)
            after = i + 1 + len(name)
            if name in ("frac", "dfrac", "tfrac"):
                num = _read_group(s, after)
                den = _read_group(s, num[1]) if num else None
                if num and den:
                    out.append(f"{_bracket(_convert(num[0]))} / {_bracket(_convert(den[0]))}")
                    i = den[1]
                    continue
            if name == "sqrt":
                arg = _read_group(s, after)
                if arg:
                    out.append(f"√{_bracket(_convert(arg[0]))}")
                    i = arg[1]
                    continue
            if name in ("text", "mathrm", "mathbf", "operatorname"):
                arg = _read_group(s, after)
                if arg:
                    out.append(_convert(arg[0]))
                    i = arg[1]
                    continue
            if name in ("left", "right"):
                i = after
                continue
            if name in ("quad", "qquad"):
                out.append("  ")
                i = after
                continue
            known = _SYMBOLS.get(name) or (name if name in _FUNCTIONS else None)
            if known is not None:
                out.append(known)
                i = after
                continue
            arg = _read_group(s, after)
            out.append(f"\\{name}{{{_convert(arg[0])}}}" if arg else f"\\{name}")
            i = arg[1] if arg else after
            continue
        if ch in "^_":
            mapping = _SUPERSCRIPTS if ch == "^" else _SUBSCRIPTS
            group = _read_group(s, i + 1)
            raw = group[0] if group else (s[i + 1] if i + 1 < len(s) else "")
            out.append(_script(_convert(raw), mapping, ch))
            i = group[1] if group else i + 2
            continue
        if ch in "{}":
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def formula_to_readable(latex: str) -> str:
    """Readable Unicode version of a simple LaTeX formula, e.g. ``x = (−b ± √(b² − 4ac)) / (2a)``.

    Port of the frontend's formula.ts: common commands become Unicode; anything unknown is left
    exactly as written. The result is plain text (callers escape it for their format)."""
    text = _convert(strip_formula_delimiters(clean_text(latex)))
    text = re.sub(r"([A-Za-z0-9_⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ)])\s*-\s*", r"\1 − ", text)
    text = text.replace("-", "−")
    text = re.sub(r"\s*([=±∓×÷≤≥≠≈<>+])\s*", r" \1 ", text)
    text = re.sub(r"([(])\s+", r"\1", text)
    text = re.sub(r"\s+([)])", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


# ── LaTeX tables ────────────────────────────────────────────────────────────


@dataclass
class ParsedTable:
    """A LaTeX ``tabular`` read as a grid. ``rows`` is rectangular; a merged area keeps its text in
    its top-left cell and "" elsewhere. ``merges`` are (row0, col0, row1, col1), inclusive."""

    rows: list[list[str]]
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)

    @property
    def width(self) -> int:
        return len(self.rows[0]) if self.rows else 0

    def header_rows(self) -> int:
        """Rows that form the header: the first row, extended down by any cell merged from it."""
        end = 0
        for r0, _c0, r1, _c1 in self.merges:
            if r0 == 0:
                end = max(end, r1)
        return min(end + 1, len(self.rows))

    def covered(self) -> dict[tuple[int, int], tuple[int, int, int, int] | None]:
        """(row, col) -> the merge whose anchor it is, or None when it is hidden inside a merge."""
        cells: dict[tuple[int, int], tuple[int, int, int, int] | None] = {}
        for merge in self.merges:
            r0, c0, r1, c1 = merge
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    cells[(r, c)] = merge if (r, c) == (r0, c0) else None
        return cells


_RULES = re.compile(
    r"\\(?:hline|toprule|midrule|bottomrule|hdashline|endhead|endfirsthead|endfoot|endlastfoot)\b"
    r"|\\(?:cline|cmidrule)(?:\([^)]*\))?\{[^}]*\}"
)
_NESTED = re.compile(r"\\begin\{(?!tabular\})")
_TEXT_COMMANDS = ("textbf", "textit", "emph", "underline", "textrm", "textsf", "texttt", "mbox",
                  "makecell", "thead", "makebox", "shortstack", "text", "textsuperscript",
                  "textsubscript", "textnormal", "textup", "textsc")


def _split_top(text: str, sep: str) -> list[str]:
    """Splits on ``sep`` ("&" or "\\\\") outside braces, ignoring escaped "\\&"."""
    parts: list[str] = []
    depth = 0
    start = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            if sep == "\\\\" and depth == 0 and text.startswith("\\\\", i):
                parts.append(text[start:i])
                i += 2
                start = i
                continue
            i += 2  # escaped char or command start: never a separator
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return parts


# A line break inside a cell (\linebreak{}, \newline): read as a space.
_CELL_BREAK = re.compile(r"(?<!\\)\\(?:linebreak|newline)(?![A-Za-z])\s*(?:\[[^\]]*\])?(?:\s*\{\s*\})?")
# Layout switches with no text of their own, left in a cell by some OCR output.
_CELL_SWITCHES = re.compile(
    r"\\(?:centering|raggedright|raggedleft|arraybackslash|bfseries|itshape|normalfont|small|footnotesize"
    r"|hfill|par|noindent|null)(?![A-Za-z])\s*(?:\{\s*\})?"
)
_OPEN_TEXT_COMMAND = re.compile(r"\\(?:%s)\s*(?:\[[^\]]*\])?\{" % "|".join(_TEXT_COMMANDS))


def _brace_counts(text: str) -> tuple[int, int]:
    """Unescaped "{" and "}" in ``text``."""
    opens = closes = 0
    i = 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "{":
            opens += 1
        elif text[i] == "}":
            closes += 1
        i += 1
    return opens, closes


def _balance_rows(body: str) -> str:
    r"""Repairs a table whose braces do not balance, e.g. a header cell ``\thead{Total \\`` the OCR
    never closed. Without this, every row after it lands inside that one cell. A row break at the
    end of a line closes any group still open there; a stray "}" is dropped. A table whose braces
    balance is returned unchanged."""
    opens, closes = _brace_counts(body)
    if opens == closes:
        return body
    out: list[str] = []
    depth = 0
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            if body.startswith("\\\\", i) and depth > 0 and re.match(r"[ \t]*(?:\[[^\]\n]*\])?[ \t]*(?:\n|$)", body[i + 2 :]):
                out.append("}" * depth)
                depth = 0
            out.append(body[i : i + 2])
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            if depth == 0:
                i += 1
                continue
            depth -= 1
        out.append(ch)
        i += 1
    return "".join(out) + "}" * depth


def _unescape_cell(cell: str) -> str:
    text = strip_inline_markup(cell.strip())
    text = _CELL_SWITCHES.sub(" ", _CELL_BREAK.sub(" ", text))
    for _ in range(3):  # nested formatting such as \textbf{\emph{x}}
        text = re.sub(
            r"\\(?:%s)\s*(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}" % "|".join(_TEXT_COMMANDS),
            lambda m: m.group(1).replace("\\\\", " "),
            text,
        )
    if _OPEN_TEXT_COMMAND.search(text):  # a formatting command left open: keep its text
        text = _OPEN_TEXT_COMMAND.sub("", text)
        opens, closes = _brace_counts(text)
        if opens != closes:
            text = re.sub(r"(?<!\\)[{}]", "", text)
    text = re.sub(r"\\([&%$#_{}])", r"\1", text)
    text = text.replace("\\textbackslash", "\\").replace("~", " ")
    return re.sub(r"\s+", " ", text).strip()


def _span_command(cell: str, name: str, args: int) -> tuple[list[str], str] | None:
    """``\\name[opt]{a}{b}{content}`` at the start of ``cell`` -> ([a, b], content)."""
    match = re.match(r"\s*\\%s\s*(?:\[[^\]]*\])?\s*" % name, cell)
    if not match:
        return None
    pos = match.end()
    values: list[str] = []
    for _ in range(args + 1):
        while pos < len(cell) and cell[pos].isspace():
            pos += 1
        if pos < len(cell) and cell[pos] == "[":  # optional argument between groups (\multirow)
            close = cell.find("]", pos)
            if close < 0:
                return None
            pos = close + 1
            while pos < len(cell) and cell[pos].isspace():
                pos += 1
        group = _read_group(cell, pos)
        if not group:
            return None
        values.append(group[0])
        pos = group[1]
    if cell[pos:].strip():
        return None  # text after the command: not a cell we understand
    return values[:-1], values[-1]


def parse_latex_table(latex: str) -> ParsedTable | None:
    """Reads the ``tabular`` tables the OCR service returns (and the ones corrections write back),
    including merged cells written with ``\\multicolumn`` / ``\\multirow``. Returns None for anything
    it does not understand (nested environments, malformed spans), so callers can fall back to the
    original source instead of a possibly wrong grid."""
    text = clean_text(latex)
    match = re.search(r"\\begin\{tabular\}\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\})?([\s\S]*?)(?:\\end\{tabular\}|$)", text)
    if not match:
        return None
    body = match.group(2)
    if _NESTED.search(body) or "\\begin{tabular}" in body:
        return None
    body = _balance_rows(_RULES.sub("", body).replace("\\tabularnewline", "\\\\"))

    raw_rows: list[list[str]] = []
    for row in _split_top(body, "\\\\"):
        row = re.sub(r"^\s*\[[^\]]*\]", "", row).strip()  # "\\[2pt]" spacing after a row break
        if row:
            raw_rows.append(_split_top(row, "&"))
    if not raw_rows:
        return None

    cells: dict[tuple[int, int], str] = {}
    merges: list[tuple[int, int, int, int]] = []
    widths: list[int] = []
    for r, row in enumerate(raw_rows):
        c = 0
        for raw in row:
            colspan, rowspan, content = 1, 1, raw
            multi = _span_command(content, "multicolumn", 2)
            if multi is None and "\\multicolumn" in content:
                return None
            if multi:
                try:
                    colspan = int(multi[0][0].strip())
                except ValueError:
                    return None
                content = multi[1]
            multi_row = _span_command(content, "multirow", 2)
            if multi_row is None and "\\multirow" in content:
                return None
            if multi_row:
                try:
                    rowspan = int(multi_row[0][0].strip())
                except ValueError:
                    return None
                content = multi_row[1]
            if colspan < 1 or colspan > 100 or rowspan == 0 or abs(rowspan) > 100:
                return None
            cells[(r, c)] = _unescape_cell(content)
            if colspan > 1 or abs(rowspan) > 1:
                if rowspan > 0:
                    r0, r1 = r, min(r + rowspan - 1, len(raw_rows) - 1)
                else:  # \multirow{-n}: text written in the last row of the span
                    r0, r1 = max(0, r + rowspan + 1), r
                merges.append((r0, c, r1, c + colspan - 1))
            c += colspan
        widths.append(c)

    width = max(widths)
    rows = [[cells.get((r, c), "") for c in range(width)] for r in range(len(raw_rows))]

    final: list[tuple[int, int, int, int]] = []
    taken: set[tuple[int, int]] = set()
    for r0, c0, r1, c1 in merges:
        if (r0, c0) != (r1, c1):
            # Text for a negative \multirow sits in the last row: move it to the top-left cell.
            if not rows[r0][c0]:
                for r in range(r0, r1 + 1):
                    if rows[r][c0]:
                        rows[r0][c0], rows[r][c0] = rows[r][c0], ""
                        break
            area = {(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)}
            others = area - {(r0, c0)}
            # Conservative: a merge never hides text, and merges never overlap.
            if any(rows[r][c] for r, c in others) or area & taken:
                if r1 > r0:  # keep the horizontal part if that is consistent
                    row_area = {(r0, c) for c in range(c0, c1 + 1)}
                    if c1 > c0 and not (row_area & taken) and not any(rows[r0][c] for c in range(c0 + 1, c1 + 1)):
                        final.append((r0, c0, r0, c1))
                        taken |= row_area
                continue
            final.append((r0, c0, r1, c1))
            taken |= area
    return ParsedTable(rows=rows, merges=final)


# ── Titles and paragraphs the OCR put inside a table ────────────────────────

_TABLE_PARTS = re.compile(
    r"(\\begin\{tabular\}\s*(?:\{(?:[^{}]|\{[^{}]*\})*\})?)([\s\S]*?)(\\end\{tabular\}|$)"
)
PARAGRAPH_ROW_CHARS = 120  # a single-cell row this long (or this many words) is a paragraph
PARAGRAPH_ROW_WORDS = 20
_MIN_KEPT_ROWS = 2


def _single_cell(table: ParsedTable, r: int) -> str | None:
    """The text of row ``r`` when it holds exactly one non-empty cell, else None."""
    filled = [cell for cell in table.rows[r] if cell.strip()]
    return filled[0] if len(filled) == 1 else None


def _full_width(table: ParsedTable, r: int) -> bool:
    return any(m[0] == r and m[2] == r and m[1] == 0 and m[3] == table.width - 1 for m in table.merges)


def _is_paragraph(text: str) -> bool:
    return len(text) >= PARAGRAPH_ROW_CHARS or len(text.split()) >= PARAGRAPH_ROW_WORDS


def _table_edges(table: ParsedTable) -> tuple[list[str], list[str], int, int]:
    """(titles, after, first kept row, end of kept rows). Titles: single-cell rows merged across
    the full width at the top. After: whole paragraphs as single-cell rows at the bottom (with a
    full-width heading row just before them). At least two rows always stay in the table."""
    if table.width < 2:
        return [], [], 0, len(table.rows)
    start, end = 0, len(table.rows)
    titles: list[str] = []
    while end - start > _MIN_KEPT_ROWS and _full_width(table, start) and _single_cell(table, start):
        titles.append(_single_cell(table, start) or "")
        start += 1
    after: list[str] = []
    while end - start > _MIN_KEPT_ROWS and (text := _single_cell(table, end - 1)) and _is_paragraph(text):
        after.insert(0, text)
        end -= 1
    if after:
        while end - start > _MIN_KEPT_ROWS and _full_width(table, end - 1) and (text := _single_cell(table, end - 1)):
            after.insert(0, text)
            end -= 1
    return titles, after, start, end


def _keep_rows(latex: str, start: int, end: int) -> str | None:
    """The table's LaTeX with only rows ``start..end-1`` (counted as ``parse_latex_table`` counts
    them). Rules (\\hline) of the rows left out stay, so the table keeps its lines."""
    match = _TABLE_PARTS.search(clean_text(latex))
    if not match:
        return None
    head, body, tail = match.groups()
    segments = _split_top(_balance_rows(body.replace("\\tabularnewline", "\\\\")), "\\\\")
    kept: list[str] = []
    carried = ""
    row = 0
    for segment in segments:
        content = re.sub(r"^\s*\[[^\]]*\]", "", _RULES.sub("", segment)).strip()
        if not content:
            kept.append(carried + segment)
            carried = ""
            continue
        if start <= row < end:
            kept.append(carried + segment)
            carried = ""
        else:
            rules = " ".join(m.group(0) for m in _RULES.finditer(segment))
            carried += rules + " " if rules else ""
        row += 1
    if carried:
        kept.append(carried)
    return head + "\\\\".join(kept) + (tail or "\\end{tabular}")


def split_table_edges(result: Mapping[str, Any]) -> dict:
    """For the written exports (finding 1.5): a title row the OCR read as the table's first row
    becomes the table's caption, and whole paragraphs it read as the last rows become text after
    the table, so the spreadsheet holds only the table and the text reads in order. Returns a new
    result; the stored result, the review page and the JSON export keep the OCR's own reading.
    New elements carry no box (they are text, not a region on the page)."""
    out = dict(result)
    pages: list[dict] = []
    for page in result.get("pages") or []:
        elements: list[dict] = []
        for element in page.get("elements") or []:
            parsed = parse_latex_table(element_text(element)) if element.get("type") == "Table" else None
            titles, after, start, end = _table_edges(parsed) if parsed else ([], [], 0, 0)
            trimmed = _keep_rows(element_text(element), start, end) if titles or after else None
            if trimmed is None:
                elements.append(element)
                continue
            if titles:
                title = " ".join(titles)
                if elements and elements[-1].get("type") == "Caption":
                    elements.insert(len(elements) - 1, {"type": "Text", "text": title})
                else:
                    elements.append({"type": "Caption", "text": title})
            elements.append({**element, "text": trimmed})
            for text in after:
                kind = "Text" if _is_paragraph(text) else "Section-header"
                elements.append({"type": kind, "text": text})
        pages.append({**page, "elements": elements})
    out["pages"] = pages
    return out


# ── Tidy text for the written exports ───────────────────────────────────────

# Chinese, Japanese and Korean script: a document with any keeps its fullwidth punctuation.
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯豈-﫿]")
# Fullwidth / CJK punctuation as an ordinary character (U+FF01..FF5E map by NFKC).
_FULLWIDTH = {"【": "[", "】": "]", "〔": "(", "〕": ")", "「": '"', "」": '"', "『": '"', "』": '"',
              "〈": "<", "〉": ">", "《": '"', "》": '"', "、": ",", "。": ".", "　": " "}
_FULLWIDTH_RE = re.compile("[%s！-～]" % "".join(_FULLWIDTH))
# "ke- 18" / "kanak- kanak": a hyphen at a line join, with the space the OCR put in its place.
# The hyphen is kept (Malay "ke-18" needs it); "pre- and post-war" keeps its open hyphen.
_HYPHEN_SPACE = re.compile(r"(?<=[^\W\d_])- (?=[^\W_])(?!(?:and|or|to|dan|atau|hingga|sehingga)\b)")
# A URL, up to its last "/" before a line join: "http://x.blogspot.com/2012/04/".
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|edu|gov|my|io|co|info)\b\S*")
# The next piece of a split URL: "telepuk.html" (it must hold a "." or "/" to count).
_URL_PART = re.compile(r" ([\w.~%-]+(?:/[\w.~%/-]*)?)(?=[\s,;)]|$)")


def _fullwidth(text: str) -> str:
    """"【No.：12】，ok" -> "[No.: 12], ok": the ordinary character, and after a comma, colon,
    semicolon, "!" or "?" a space before the next word (the fullwidth form carried its own)."""

    def plain(match: re.Match) -> str:
        char = _FULLWIDTH.get(match.group(0)) or unicodedata.normalize("NFKC", match.group(0))
        following = text[match.end():match.end() + 1]
        if char in ",:;!?" and following and not following.isspace() and not following.isdigit():
            char += " "
        return char

    return _FULLWIDTH_RE.sub(plain, text)


def _rejoin(text: str) -> str:
    """"abad ke- 18" -> "abad ke-18"; "x.com/2012/04/ telepuk.html" -> "x.com/2012/04/telepuk.html"."""
    text = _HYPHEN_SPACE.sub("-", text)
    out: list[str] = []
    pos = 0
    for match in _URL.finditer(text):
        if match.start() < pos:
            continue
        out.append(text[pos:match.end()])
        pos = match.end()
        while text[pos - 1] == "/":
            part = _URL_PART.match(text, pos)
            if not part or not re.search(r"[./]", part.group(1)):
                break
            out.append(part.group(1))
            pos = part.end()
    out.append(text[pos:])
    return "".join(out)


# A picture region this small is an icon or a bullet on a screenshot, not a figure (finding 3.5):
# both sides under this share of the page, and an area under TINY_PICTURE_AREA. A logo stays.
TINY_PICTURE_SIDE = 0.08
TINY_PICTURE_AREA = 0.0025


def is_tiny_picture(element: Mapping[str, Any]) -> bool:
    if element.get("type") != "Picture":
        return False
    box = usable_bbox(element.get("bbox"))
    if box is None:
        return False
    width, height = box[2] - box[0], box[3] - box[1]
    return width < TINY_PICTURE_SIDE and height < TINY_PICTURE_SIDE and width * height < TINY_PICTURE_AREA


def has_words(text: str) -> bool:
    """Any letter or digit: "?" or "•" alone read inside an icon is not text worth showing."""
    return any(ch.isalnum() for ch in text)


def tidy_for_export(result: Mapping[str, Any]) -> dict:
    """Small clean-ups for the written exports. A hyphen at a line join loses the space after it
    and a URL split across lines is joined again (finding 2.3); in a document without Chinese,
    Japanese or Korean script, fullwidth punctuation (【】，：) becomes ordinary punctuation (2.6);
    tiny picture regions (icons) are left out, and text read inside a picture that is only
    symbols is dropped (3.5). Formulas are left alone; tables only get the punctuation change.
    Returns a new result."""
    latin = not any(
        _CJK.search(element_text(e)) for p in result.get("pages") or [] for e in p.get("elements") or []
    )
    out = dict(result)
    pages = []
    for page in result.get("pages") or []:
        elements = []
        for element in page.get("elements") or []:
            kind = element.get("type")
            text = element_text(element)
            if is_tiny_picture(element):
                continue
            if kind == "Picture" and text and not has_words(text):
                elements.append({**element, "text": ""})
                continue
            if kind == "Formula" or not text:
                elements.append(element)
                continue
            tidy = _fullwidth(text) if latin else text
            if kind != "Table":
                tidy = _rejoin(tidy)
            elements.append(element if tidy == text else {**element, "text": tidy})
        pages.append({**page, "elements": elements})
    out["pages"] = pages
    return out


# ── Repeated page furniture ─────────────────────────────────────────────────

EDGE_ZONE = 0.12  # the top and bottom share of a page where running headers and footers sit
_FURNITURE_TYPES = ("Title", "Section-header", "Text", "Caption", "Picture")
_BOX_GRID = 0.02  # pictures in the same place: boxes equal to this precision
LOGO_MAX_AREA = 0.05  # a larger picture is never treated as a repeated logo


def _furniture_key(element: Mapping[str, Any]) -> tuple | None:
    """What makes two elements "the same" on different pages, or None when it cannot repeat.
    Text: lower case; in a page header or footer, or plain text at the foot of the page, every
    run of digits the same ("109 KPM" ~ "110 KPM"), never in headings ("Part 1" is not "Part 2").
    Pictures: a small one's box on a 2% grid (a logo is drawn in the same place at the same size)."""
    kind = element.get("type")
    if kind not in _FURNITURE_TYPES:
        return None
    if kind == "Picture":
        box = usable_bbox(element.get("bbox"))
        # Only a small picture is a logo: a photo placed the same way on every page is content.
        if box is None or (box[2] - box[0]) * (box[3] - box[1]) > LOGO_MAX_AREA:
            return None
        return ("picture", *(round(v / _BOX_GRID) for v in box))
    text = " ".join(element_text(element).lower().split())
    box = usable_bbox(element.get("bbox"))
    footer_like = raw_type(element) in ("page-header", "page-footer") or (
        kind in ("Text", "Caption") and box is not None and (box[1] + box[3]) / 2 > 1 - EDGE_ZONE
    )
    if footer_like:  # page numbers: "109 KPM" ~ "110 KPM"; never for headings ("Part 1", "Part 2")
        text = re.sub(r"\d+", "#", text)
    return ("text", text) if text.strip("# ") else None


def _at_edge(element: Mapping[str, Any]) -> bool:
    if raw_type(element) in ("page-header", "page-footer"):
        return True
    box = usable_bbox(element.get("bbox"))
    if box is None:
        return False
    middle = (box[1] + box[3]) / 2
    return middle < EDGE_ZONE or middle > 1 - EDGE_ZONE


def repeated_elements(result: Mapping[str, Any]) -> set[tuple[int, int]]:
    """(page position, element index) of page furniture repeated from an earlier page (finding
    2.1): a running header or footer, page-number line or logo. It is something at the top or
    bottom of the page (or marked page header/footer) that recurs on two or more pages (a picture
    only when it is small, in the same place), or a Title with the same text on three or more
    pages. The first occurrence is never in the set, so nothing that appears only once is lost."""
    pages = list(result.get("pages") or [])
    if len(pages) < 2:
        return set()
    seen: dict[tuple, list[tuple[int, int, bool]]] = {}
    for p, page in enumerate(pages):
        keys_here: set[tuple] = set()
        for i, element in enumerate(page.get("elements") or []):
            key = _furniture_key(element)
            if key is None or key in keys_here:
                continue
            keys_here.add(key)
            seen.setdefault(key, []).append((p, i, _at_edge(element)))
    out: set[tuple[int, int]] = set()
    for key, places in seen.items():
        edge = [(p, i) for p, i, at_edge in places if at_edge]
        kind = pages[places[0][0]]["elements"][places[0][1]].get("type")
        if len(edge) >= 2:
            out.update(edge[1:])
        elif len(places) >= 3 and kind == "Title":
            out.update((p, i) for p, i, _ in places[1:])
    return out


def number_figures(result: Mapping[str, Any]) -> dict:
    """Each Picture's number on its page ("_figure", one-based), counted before anything is left
    out of an export, so a picture keeps its file name (page_001_figure_002) whether the logo or
    icon before it is written or not, and the JSON export's names still match. A new result."""
    out = dict(result)
    pages = []
    for page in result.get("pages") or []:
        figure = 0
        elements = []
        for element in page.get("elements") or []:
            if element.get("type") == "Picture":
                figure += 1
                element = {**element, "_figure": figure}
            elements.append(element)
        pages.append({**page, "elements": elements})
    out["pages"] = pages
    return out


def drop_repeated(result: Mapping[str, Any]) -> dict:
    """The result without the repeats ``repeated_elements`` finds; a new result."""
    repeats = repeated_elements(result)
    if not repeats:
        return dict(result)
    out = dict(result)
    out["pages"] = [
        {**page, "elements": [e for i, e in enumerate(page.get("elements") or []) if (p, i) not in repeats]}
        for p, page in enumerate(result.get("pages") or [])
    ]
    return out


# ── Two header rows the OCR read as one ─────────────────────────────────────

# "INDIVIDUAL 30/09/2026": words, then a date or a year, in one header cell.
_WORDS_THEN_DATE = re.compile(
    r"^(?P<label>.*?[^\W\d_].*?)\s+(?P<date>\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|(?:19|20)\d{2})$"
)
_FIGURE = re.compile(r"^\(?-?[\d,]+(?:\.\d+)?\)?$")


def _escape_cell(text: str) -> str:
    return re.sub(r"([&%$#_{}])", r"\\\1", text.replace("\\", "\\textbackslash "))


def _raw_cell_text(raw: str) -> str:
    """A cell's text from its source, inside any \\multicolumn / \\multirow."""
    for name in ("multicolumn", "multirow"):
        span = _span_command(raw, name, 2)
        if span:
            raw = span[1]
    return _unescape_cell(raw)


def _cycle(values: list[str]) -> int | None:
    """The length of the shortest repeating cycle, when the values repeat: [a, b, a, b] -> 2."""
    n = len(values)
    for k in range(2, n):
        if n % k == 0 and all(values[i] == values[i % k] for i in range(n)):
            return k
    return None


def _split_header(latex: str) -> str | None:
    """Finding 1.4: the OCR wrote a two-row header ("INDIVIDUAL QUARTER" over two dates, twice) as
    one row of "INDIVIDUAL 30/09/2026 | QUARTER 30/09/2025 | CUMULATIVE 30/09/2026 | ...". When
    every cell of a header row is words and a date, and the dates repeat in a cycle, the row
    becomes two: the words of each cycle joined in one merged cell, and the dates below. Returns
    the table with only that row rewritten (every other row keeps its source), or None."""
    parsed = parse_latex_table(latex)
    match = _TABLE_PARTS.search(clean_text(latex))
    if parsed is None or match is None:
        return None
    figure_rows = [r for r, row in enumerate(parsed.rows) if any(_FIGURE.match(c.strip()) for c in row if c.strip())]
    header_end = min(figure_rows[0] if figure_rows else len(parsed.rows), 3)
    head, body, tail = match.groups()
    segments = _split_top(_balance_rows(body.replace("\\tabularnewline", "\\\\")), "\\\\")
    content_segments = [i for i, seg in enumerate(segments)
                        if re.sub(r"^\s*\[[^\]]*\]", "", _RULES.sub("", seg)).strip()]
    for r in range(header_end):
        texts = [c.strip() for c in parsed.rows[r] if c.strip()]
        parts = [_WORDS_THEN_DATE.match(t) for t in texts]
        if len(texts) < 4 or not all(parts):
            continue
        dates = [m.group("date") for m in parts]
        k = _cycle(dates)
        if k is None:
            continue
        # The cells before the first labelled one (a blank corner) keep their source.
        segment = segments[content_segments[r]]
        rules = "".join(m.group(0) + " " for m in _RULES.finditer(segment))
        raw = _split_top(_RULES.sub("", segment), "&")
        lead = 0
        while lead < len(raw) and not _raw_cell_text(raw[lead]):
            lead += 1
        others = [row for i, row in enumerate(parsed.rows) if i != r]
        width = max((max((c for c, cell in enumerate(row) if cell.strip()), default=-1) + 1 for row in others), default=0)
        if lead + len(texts) != width:
            return None  # the cells do not line up with the table's columns: leave it alone
        labels = [" ".join(_escape_cell(m.group("label")) for m in parts[g:g + k]) for g in range(0, len(parts), k)]
        top = raw[:lead] + [f"\\multicolumn{{{k}}}{{c}}{{{label}}}" for label in labels]
        below = [" "] * lead + [_escape_cell(d) for d in dates]
        segments[content_segments[r]:content_segments[r] + 1] = [
            rules + " & ".join(top), "\n" + " & ".join(below)]
        return head + "\\\\".join(segments) + (tail or "\\end{tabular}")
    return None


def repair_table_headers(result: Mapping[str, Any]) -> dict:
    """``_split_header`` on every table of the result (for the written exports); a new result."""
    out = dict(result)
    pages = []
    for page in result.get("pages") or []:
        elements = []
        for element in page.get("elements") or []:
            fixed = _split_header(element_text(element)) if element.get("type") == "Table" else None
            elements.append({**element, "text": fixed} if fixed else element)
        pages.append({**page, "elements": elements})
    out["pages"] = pages
    return out


@dataclass
class FoundTable:
    number: int  # 1-based, document order
    page: int  # 1-based
    caption: str | None
    parsed: ParsedTable | None
    latex: str



def collect_tables(result: Mapping[str, Any]) -> list[FoundTable]:
    """Every Table element in reading order (numbered 1.. like the review page, including tables
    that are empty or cannot be read as a grid), with the Caption directly before it if any."""
    tables: list[FoundTable] = []
    for page in result.get("pages") or []:
        elements = page.get("elements") or []
        for index, element in enumerate(elements):
            if element.get("type") != "Table":
                continue
            latex = element_text(element).strip()
            previous = elements[index - 1] if index > 0 else None
            caption = element_text(previous).strip() if previous and previous.get("type") == "Caption" else None
            tables.append(
                FoundTable(
                    number=len(tables) + 1,
                    page=page_label(page),
                    caption=caption or None,
                    parsed=parse_latex_table(latex) if latex else None,
                    latex=latex,
                )
            )
    return tables


# ── Boxes ───────────────────────────────────────────────────────────────────

_TOLERANCE = 0.02
_MIN_SIZE = 0.002


def usable_bbox(bbox: Any) -> tuple[float, float, float, float] | None:
    """(xmin, ymin, xmax, ymax) clamped to 0..1, or None when the box cannot be used (port of
    bbox.ts ``usableBBox``)."""
    if not isinstance(bbox, Mapping):
        return None
    try:
        values = [bbox[k] for k in ("xmin", "ymin", "xmax", "ymax")]
    except KeyError:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return None
    if not all(v == v and abs(v) != float("inf") for v in values):
        return None
    if any(v < -_TOLERANCE or v > 1 + _TOLERANCE for v in values):
        return None
    xmin, ymin, xmax, ymax = (min(max(float(v), 0.0), 1.0) for v in values)
    if xmax - xmin < _MIN_SIZE or ymax - ymin < _MIN_SIZE:
        return None
    return xmin, ymin, xmax, ymax


# ── Element text for "flat" formats ─────────────────────────────────────────


def table_as_lines(element: Mapping[str, Any], sep: str) -> str:
    """A table's rows joined by ``sep`` (one row per line), or its source if it is not a grid."""
    text = element_text(element)
    parsed = parse_latex_table(text)
    if parsed:
        return "\n".join(sep.join(row) for row in parsed.rows)
    return text


def has_content(result: Mapping[str, Any]) -> bool:
    """Any text, or any picture (which docx/html/md can show)."""
    for _page, _i, element in iter_elements(result):
        if element_text(element).strip() or element.get("type") == "Picture":
            return True
    return False


# ── Pictures ────────────────────────────────────────────────────────────────


@dataclass
class Crop:
    png: bytes
    width: int
    height: int


def load_crop(crops: Mapping[str, bytes], image_url: Any) -> Crop | None:
    """The crop for ``image_url`` as PNG bytes with its size, or None if missing or unreadable."""
    if not isinstance(image_url, str) or not image_url:
        return None
    data = crops.get(image_url)
    if not data:
        return None
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            width, height = image.size
            if image.format == "PNG":
                return Crop(bytes(data), width, height)
            if image.mode not in ("RGB", "RGBA", "L", "LA"):
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            buffer = io.BytesIO()
            image.save(buffer, "PNG")
            return Crop(buffer.getvalue(), width, height)
    except Exception:  # noqa: BLE001 - an unreadable crop is shown as unavailable
        return None


def picture_names(result: Mapping[str, Any]) -> dict[tuple[int, int], str]:
    """(page_number, element index) -> "page-P-picture-N.png" (both one-based, N per page)."""
    names: dict[tuple[int, int], str] = {}
    for page in result.get("pages") or []:
        n = 0
        for index, element in enumerate(page.get("elements") or []):
            if element.get("type") == "Picture":
                n += 1
                names[(page.get("page_number"), index)] = f"page-{page_label(page)}-picture-{n}.png"
    return names


def simplify_to(text: str, supported) -> str:
    """Characters ``supported(ch)`` rejects are simplified (NFKD, accents dropped) or become "?"."""
    out = []
    for ch in text:
        if ch == "\n" or supported(ch):
            out.append(ch)
            continue
        simple = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        out.append(simple if simple and all(supported(c) for c in simple) else "?")
    return "".join(out)


# ── Labels (the words the exporters add themselves) ─────────────────────────

LANGUAGES = ("en", "ms")

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "page_of": "Page {n} of {total}",
        "table_n": "Table {n}",
        "table_not_grid": "{label} (this table could not be read as a grid; its source is shown)",
        "latex_source": "LaTeX source",
        "recognised_from": "Text recognised from: {name}",
        "image_n": "Image {n}",
        "image_from_page": "Image {n} from page {p}",
        "image_unavailable": "Image {n} (page {p}): image unavailable.",
        "image_unavailable_short": "(image unavailable)",
        "image_description": "Image description (generated)",
        "image_no_description": "Image (no description available)",
        "text_in_image": "Text in the image",
        "caption": "Caption",
        "summary": "Summary",
        "document": "Document",
        "pages": "Pages",
        "goal": "Goal",
        "exported": "Exported",
        "tables": "Tables",
        "col_table": "Table",
        "col_sheet": "Sheet",
        "col_page": "Page",
        "col_rows": "Rows",
        "col_columns": "Columns",
        "col_caption": "Caption",
        "not_grid_note": "This table could not be read as a grid. Its source text is below.",
        "not_grid_index": "(not a grid: source text)",
        "sheet_name": "Table {n} (p{p})",
        "key_information": "Key information",
        "line_items": "Line items",
        "document_type": "Document type",
        "col_field": "Field",
        "col_value": "Value",
        "col_normalised": "Normalised",
        "col_source": "Source",
        "col_evidence": "Evidence",
        "source_document": "From the document",
        "source_ai": "Suggested by AI (found in document)",
        "source_ai_inferred": "AI-inferred (not found in document text)",
        "source_user": "Entered by user",
        "source_missing": "Not found",
        "contents": "Contents",
        "page_header": "Page header",
        "page_footer": "Page footer",
        "footnote": "Footnote",
        "formula": "Formula",
    },
    "ms": {
        "page_of": "Halaman {n} daripada {total}",
        "table_n": "Jadual {n}",
        "table_not_grid": "{label} (jadual ini tidak dapat dibaca sebagai grid; teks sumbernya dipaparkan)",
        "latex_source": "Sumber LaTeX",
        "recognised_from": "Teks dikenal pasti daripada: {name}",
        "image_n": "Imej {n}",
        "image_from_page": "Imej {n} dari halaman {p}",
        "image_unavailable": "Imej {n} (halaman {p}): imej tidak tersedia.",
        "image_unavailable_short": "(imej tidak tersedia)",
        "image_description": "Huraian imej (dijana)",
        "image_no_description": "Imej (tiada huraian)",
        "text_in_image": "Teks dalam imej",
        "caption": "Kapsyen",
        "summary": "Ringkasan",
        "document": "Dokumen",
        "pages": "Halaman",
        "goal": "Matlamat",
        "exported": "Dieksport",
        "tables": "Jadual",
        "col_table": "Jadual",
        "col_sheet": "Helaian",
        "col_page": "Halaman",
        "col_rows": "Baris",
        "col_columns": "Lajur",
        "col_caption": "Kapsyen",
        "not_grid_note": "Jadual ini tidak dapat dibaca sebagai grid. Teks sumbernya ada di bawah.",
        "not_grid_index": "(bukan grid: teks sumber)",
        "sheet_name": "Jadual {n} (h{p})",
        "key_information": "Maklumat penting",
        "line_items": "Butiran item",
        "document_type": "Jenis dokumen",
        "col_field": "Medan",
        "col_value": "Nilai",
        "col_normalised": "Nilai piawai",
        "col_source": "Sumber",
        "col_evidence": "Bukti",
        "source_document": "Daripada dokumen",
        "source_ai": "Dicadangkan oleh AI (ditemui dalam dokumen)",
        "source_ai_inferred": "Disimpulkan oleh AI (tidak ditemui dalam teks dokumen)",
        "source_user": "Dimasukkan oleh pengguna",
        "source_missing": "Tidak ditemui",
        "contents": "Kandungan",
        "page_header": "Pengepala halaman",
        "page_footer": "Pengaki halaman",
        "footnote": "Nota kaki",
        "formula": "Formula",
    },
}


def normalise_language(language: Any) -> str:
    """"en" or "ms"; anything else (including None) falls back to "en"."""
    return language if language in LANGUAGES else "en"


class Labels:
    """``labels("image_n", n=2)`` -> "Image 2" / "Imej 2"; ``labels.lang`` is "en" or "ms"."""

    def __init__(self, language: Any = "en") -> None:
        self.lang = normalise_language(language)
        self._table = LABELS[self.lang]

    def __call__(self, key: str, **values: Any) -> str:
        return self._table[key].format(**values)
