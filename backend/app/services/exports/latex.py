"""LaTeX (.tex): one standalone file that compiles with pdflatex.

- Packages: inputenc, fontenc, lmodern, amsmath, amssymb, array, makecell, multirow, graphicx and
  hyperref, nothing else. No file is ever included (graphicx is loaded, never used for files).
- ``\\title`` is the document's name, then ``\\maketitle`` (no date). OCR pages are separated by
  ``\\clearpage`` with a ``% Page N`` comment.
- Title -> ``\\section*``, Section-header -> ``\\subsection*``, Text -> paragraph, list items ->
  ``itemize``, Caption -> ``\\textit{}`` paragraph, page headers/footers -> small text.
- Tables: the OCR's own ``tabular`` in a ``center`` environment, but only when it passes the safety
  check below (and fits its column spec and a page). Otherwise the cells read by
  ``parse_latex_table`` are escaped and rebuilt into a plain tabular; otherwise the table's text is
  written as escaped text.
- Formulas: ``\\[ ... \\]`` with the OCR's delimiters stripped, if the formula passes the safety
  check; otherwise an escaped ``\\texttt{}`` paragraph.
- Pictures: a framed placeholder (``\\fbox{\\parbox{...}}``) with "Picture", the generated
  description labelled "(generated)" and any text read inside it. No image is embedded.
- Key information (when extracted) comes first: label/value tabulars for the fields, the line
  items, the form fields and the checkboxes.
- Labels the exporter adds are English or Malay. The user's corrections are applied.

**Safety.** The LaTeX of formulas and tables comes from the OCR model and is untrusted: a scanned
page could contain ``\\input{/etc/passwd}`` or ``\\write18``. It is only passed through when every
command in it is on a small allow-list of maths and table commands (``is_safe_formula`` /
``is_safe_table``), environments are limited to a few maths/table ones, braces balance, and it has
no ``%``, ``#``, ``^^`` or non-ASCII characters. Anything else is escaped as plain text, where every
special character is neutralised (``latex_escape``). So ``\\input``, ``\\include``, ``\\write``,
``\\read``, ``\\openout``, ``\\immediate``, ``\\def``, ``\\catcode``, ``\\csname``, ``\\usepackage`` and
``\\documentclass`` are never emitted from document content.

Characters pdflatex cannot typeset with these packages (emoji, most non-Latin scripts) are left out;
a comment at the top of the file says so when that happened. Checkbox glyphs become
``$\\square$`` / ``$\\boxtimes$``.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from .common import (
    Labels,
    clean_text,
    element_text,
    page_label,
    parse_latex_table,
    raw_type,
    strip_formula_delimiters,
)

# ── Labels ───────────────────────────────────────────────────────────────────

_LABELS = {
    "en": {
        "picture": "Picture",
        "description": "Description (generated)",
        "text_in_picture": "Text in the picture",
        "key_information": "Key information",
        "line_items": "Line items",
        "form_fields": "Form fields",
        "checkboxes": "Checkboxes",
        "not_found": "Not found",
        "dropped": "Some characters that LaTeX cannot typeset with these packages (such as emoji) were left out.",
        "generated_by": "Text recognised by OCR from: {name}",
    },
    "ms": {
        "picture": "Gambar",
        "description": "Huraian (dijana)",
        "text_in_picture": "Teks dalam gambar",
        "key_information": "Maklumat penting",
        "line_items": "Butiran item",
        "form_fields": "Medan borang",
        "checkboxes": "Kotak semak",
        "not_found": "Tidak ditemui",
        "dropped": "Beberapa aksara yang tidak dapat dicetak oleh LaTeX dengan pakej ini (seperti emoji) telah ditinggalkan.",
        "generated_by": "Teks dikenal pasti oleh OCR daripada: {name}",
    },
}

PACKAGES = (
    r"\usepackage[utf8]{inputenc}",
    r"\usepackage[T1]{fontenc}",
    r"\usepackage{lmodern}",
    r"\usepackage{amsmath}",
    r"\usepackage{amssymb}",
    r"\usepackage{array}",
    r"\usepackage{makecell}",
    r"\usepackage{multirow}",
    r"\usepackage{graphicx}",
    r"\usepackage[hidelinks]{hyperref}",
)

# ── Escaping document text ───────────────────────────────────────────────────

_SPECIAL = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "^": r"\textasciicircum{}",
    "_": r"\_",
    "%": r"\%",
    "~": r"\textasciitilde{}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
    "[": "{[}",  # never read as an optional argument (e.g. after a line break)
    "]": "{]}",
    "|": r"\textbar{}",
    "\t": " ",
}

_UNCHECKED = "☐□▢❏"
_CHECKED = "☑☒⊠"

# Characters that are not a plain letter plus accents, with what pdflatex (T1, textcomp) prints.
_NAMED = {
    "\u00a0": "~", "ß": r"\ss{}", "æ": r"\ae{}", "Æ": r"\AE{}", "ø": r"\o{}", "Ø": r"\O{}", "œ": r"\oe{}",
    "Œ": r"\OE{}", "ł": r"\l{}", "Ł": r"\L{}", "đ": r"\dj{}", "Đ": r"\DJ{}", "ð": r"\dh{}", "Ð": r"\DH{}",
    "þ": r"\th{}", "Þ": r"\TH{}", "ı": r"\i{}", "¡": r"\textexclamdown{}", "¿": r"\textquestiondown{}",
    "§": r"\S{}", "¶": r"\P{}", "£": r"\pounds{}", "©": r"\textcopyright{}", "®": r"\textregistered{}",
    "°": r"\textdegree{}", "«": r"\guillemotleft{}", "»": r"\guillemotright{}", "‹": r"\guilsinglleft{}",
    "›": r"\guilsinglright{}", "–": "--", "—": "---", "‘": "`", "’": "'", "‚": ",", "“": "``", "”": "''",
    "„": ",,", "…": r"\ldots{}", "•": r"\textbullet{}", "·": r"\textperiodcentered{}", "€": "EUR",
    "¢": "c", "¥": "JPY", "™": r"\texttrademark{}", "′": "'", "″": "''", "−": "-", "‐": "-", "‑": "-",
    "\u2009": " ", "\u202f": " ", "\u2002": " ", "\u2003": " ", "\u200b": "", "\ufeff": "",
    "±": r"$\pm$", "×": r"$\times$", "÷": r"$\div$", "µ": r"$\mu$", "≤": r"$\leq$", "≥": r"$\geq$",
    "≠": r"$\neq$", "≈": r"$\approx$", "→": r"$\rightarrow$", "←": r"$\leftarrow$", "∞": r"$\infty$",
    "✓": r"$\checkmark$", "✔": r"$\checkmark$", "✗": r"$\times$", "✘": r"$\times$", "■": r"$\blacksquare$",
    "¹": r"\textsuperscript{1}", "²": r"\textsuperscript{2}", "³": r"\textsuperscript{3}",
    "¼": "1/4", "½": "1/2", "¾": "3/4", "ª": r"\textordfeminine{}", "º": r"\textordmasculine{}",
}
for _glyph in _UNCHECKED:
    _NAMED[_glyph] = r"$\square$"
for _glyph in _CHECKED:
    _NAMED[_glyph] = r"$\boxtimes$"

# Combining accents pdflatex can put on a letter with T1 fonts.
_ACCENTS = {
    "\u0300": "`", "\u0301": "'", "\u0302": "^", "\u0303": "~", "\u0304": "=", "\u0306": "u", "\u0307": ".",
    "\u0308": '"', "\u030a": "r", "\u030b": "H", "\u030c": "v", "\u0327": "c", "\u0328": "k",
}


class _Escaper:
    """Escapes document text; counts what had to be dropped."""

    def __init__(self) -> None:
        self.dropped = 0

    def char(self, ch: str) -> str:
        if ch in _SPECIAL:
            return _SPECIAL[ch]
        if " " <= ch <= "~":
            return ch
        if ch in _NAMED:
            return _NAMED[ch]
        decomposed = unicodedata.normalize("NFD", ch)
        base, marks = decomposed[:1], decomposed[1:]
        if base.isascii() and base.isalpha() and marks and all(m in _ACCENTS for m in marks):
            out = r"\i" if base == "i" else r"\j" if base == "j" else base  # dotless under an accent
            for mark in marks:
                out = f"\\{_ACCENTS[mark]}{{{out}}}"
            return f"{{{out}}}"
        simple = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        if simple and simple != ch and all(" " <= c <= "~" for c in simple):
            return "".join(_SPECIAL.get(c, c) for c in simple)
        if unicodedata.category(ch).startswith("Z") or ch in "\n\r":
            return " "
        self.dropped += 1
        return ""

    def text(self, value: Any) -> str:
        """One line of escaped text (line breaks become spaces)."""
        return "".join(self.char(c) for c in " ".join(clean_text(value).split()))

    def lines(self, value: Any) -> list[str]:
        return [e for e in (self.text(line) for line in clean_text(value).split("\n")) if e.strip()]

    def paragraph(self, value: Any) -> str:
        r"""Escaped text with its line breaks kept (``\\`` between non-empty lines)."""
        return " \\\\\n".join(self.lines(value))


def latex_escape(value: Any) -> str:
    """Document text as safe LaTeX (one line): every special character neutralised, characters that
    pdflatex cannot typeset dropped. Checkbox glyphs become ``$\\square$`` / ``$\\boxtimes$``."""
    return _Escaper().text(value)


# ── Safety check for OCR LaTeX ───────────────────────────────────────────────

_GREEK = (
    "alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi varpi "
    "rho varrho sigma varsigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma "
    "Upsilon Phi Psi Omega"
)
_MATH = (
    # binary operators and relations
    "pm mp times div cdot ast star circ bullet oplus ominus otimes oslash odot cap cup vee wedge setminus "
    "leq le geq ge neq ne equiv approx sim simeq cong propto prec succ preceq succeq ll gg subset supset "
    "subseteq supseteq subsetneq supsetneq in ni notin mid parallel perp models vdash dashv asymp doteq not "
    "leqslant geqslant nleq ngeq lesssim gtrsim colon "
    # arrows
    "to gets rightarrow leftarrow Rightarrow Leftarrow leftrightarrow Leftrightarrow longrightarrow "
    "longleftarrow Longrightarrow Longleftarrow longleftrightarrow mapsto uparrow downarrow Uparrow Downarrow "
    "implies iff rightleftharpoons nearrow searrow "
    # symbols
    "infty partial nabla forall exists nexists neg lnot emptyset varnothing angle triangle prime hbar ell Re "
    "Im aleph wp ldots cdots vdots ddots dots dotsc dotsb dotsm therefore because square boxtimes checkmark "
    "blacksquare top bot degree "
    # big operators and functions
    "sum prod coprod int iint iiint oint bigcup bigcap bigoplus bigotimes bigvee bigwedge sin cos tan cot "
    "sec csc arcsin arccos arctan sinh cosh tanh coth log ln lg exp lim limsup liminf max min sup inf det "
    "dim ker arg deg gcd Pr hom mod bmod pmod "
    # structures and accents
    "frac dfrac tfrac cfrac sqrt binom dbinom tbinom overline underline overbrace underbrace widehat "
    "widetilde overrightarrow overleftarrow stackrel overset underset hat bar vec dot ddot tilde acute grave "
    "breve check boxed "
    # fonts and text
    "mathrm mathbf mathit mathsf mathtt mathcal mathbb mathfrak boldsymbol text textrm textbf textit "
    "textnormal operatorname "
    # delimiters and sizes
    "left right middle big Big bigg Bigg bigl bigr Bigl Bigr biggl biggr Biggl Biggr langle rangle lfloor "
    "rfloor lceil rceil lvert rvert lVert rVert vert Vert backslash lbrace rbrace "
    # spacing and style
    "quad qquad displaystyle textstyle scriptstyle scriptscriptstyle limits nolimits "
    # environments (names are checked separately) and rules inside an array
    "begin end hline"
)
_TABLE = (
    "hline cline multicolumn multirow textbf textit emph underline textrm textsf texttt textnormal "
    "textsuperscript textsubscript thead makecell centering raggedright raggedleft arraybackslash newline "
    "tabularnewline vline bfseries itshape normalfont small footnotesize begin end"
)
# \degree is not a LaTeX command: keep the list to real ones.
MATH_COMMANDS = frozenset((_GREEK + " " + _MATH).split()) - {"degree"}
TABLE_COMMANDS = frozenset(_TABLE.split()) | MATH_COMMANDS
MATH_ENVIRONMENTS = frozenset(
    "array matrix pmatrix bmatrix Bmatrix vmatrix Vmatrix smallmatrix cases aligned gathered split".split()
)
TABLE_ENVIRONMENTS = frozenset({"tabular"})
# Control symbols (backslash + one non-letter) that are harmless: spacing and escaped specials.
_SYMBOLS = frozenset(",;:! {}%$&#_|\\")
# Never allowed, whatever the allow-lists say (they are not on them; this is a second guard).
FORBIDDEN = frozenset(
    "input include includeonly write read openout openin immediate def edef gdef xdef let catcode csname "
    "endcsname usepackage documentclass RequirePackage newcommand renewcommand providecommand special "
    "write18 ShellEscape directlua expandafter makeatletter verb url href loop".split()
)
_TOKEN = re.compile(r"\\([A-Za-z]+)|\\([\s\S])|\\$|([\s\S])")
_ROW_SPACE = re.compile(r"\s*\[\s*-?\d{1,3}(?:\.\d{1,3})?\s*(?:pt|em|ex|mm|cm)\s*\]")
_ENV_NAME = re.compile(r"\s*\{([A-Za-z*]+)\}")
MAX_FORMULA_CHARS = 4_000
MAX_TABLE_CHARS = 60_000
MAX_TABLE_ROWS = 40  # a tabular never breaks across pages: longer tables are rebuilt in parts


def _check(source: str, commands: frozenset[str], environments: frozenset[str], *, math: bool) -> list[str] | None:
    """The environment names used, in order, when ``source`` only uses allowed commands and
    environments with balanced braces and environments; otherwise None."""
    if not source.isascii() or "^^" in source or any(ord(c) < 32 and c not in "\n\t" for c in source):
        return None
    if "\x7f" in source:
        return None
    depth = 0
    stack: list[str] = []
    used: list[str] = []
    dollars = 0
    lefts = 0
    pos = 0
    while pos < len(source):
        match = _TOKEN.match(source, pos)
        if match is None:  # a lone trailing backslash
            return None
        word, symbol, char = match.group(1), match.group(2), match.group(3)
        pos = match.end()
        if match.group(0) == "\\":
            return None
        if word is not None:
            if word in FORBIDDEN or word not in commands:
                return None
            if word in ("begin", "end"):
                name = _ENV_NAME.match(source, pos)
                if not name or name.group(1) not in environments:
                    return None
                pos = name.end()
                if word == "begin":
                    stack.append(name.group(1))
                    used.append(name.group(1))
                elif not stack or stack.pop() != name.group(1):
                    return None
            elif word == "left":
                lefts += 1
            elif word == "right":
                lefts -= 1
                if lefts < 0:
                    return None
        elif symbol is not None:
            if symbol not in _SYMBOLS:
                return None
            if symbol == "\\":
                if not stack:
                    return None  # a line break outside an environment does not compile
                if source[pos:].lstrip().startswith("["):
                    spacing = _ROW_SPACE.match(source, pos)
                    if not spacing:
                        return None  # text in brackets after a line break would be read as a length
                    pos = spacing.end()
        else:
            if char in "%#":
                return None
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth < 0:
                    return None
            elif char == "$":
                if math:
                    return None
                dollars += 1
            elif char == "&" and not stack:
                return None
            elif char in "_^" and not math and dollars % 2 == 0:
                return None  # sub/superscript outside maths in a table cell does not compile
    if depth or stack or lefts or dollars % 2:
        return None
    return used


def _formula_body(latex: str) -> str:
    text = strip_formula_delimiters(clean_text(latex)).strip()
    for left, right in (("$$", "$$"), ("$", "$")):
        if len(text) > len(left) + len(right) and text.startswith(left) and text.endswith(right):
            text = text[len(left) : -len(right)].strip()
            break
    return text


def is_safe_formula(latex: str) -> bool:
    """True when the formula (delimiters stripped) may be written as LaTeX as it is."""
    body = _formula_body(latex)
    if not body or len(body) > MAX_FORMULA_CHARS:
        return False
    return _check(body, MATH_COMMANDS, MATH_ENVIRONMENTS, math=True) is not None


def _spec_columns(spec: str) -> int | None:
    """Columns of a tabular column spec such as ``|l|c|p{3cm}|`` (None if not understood)."""
    count = 0
    i = 0
    while i < len(spec):
        ch = spec[i]
        if ch in "lcr":
            count += 1
            i += 1
        elif ch in "pmb":
            count += 1
            i += 1
            group = re.match(r"\s*\{[^{}]*\}", spec[i:])
            if not group:
                return None
            i += group.end()
        elif ch in "@!<>":
            i += 1
            group = re.match(r"\s*\{(?:[^{}]|\{[^{}]*\})*\}", spec[i:])
            if not group:
                return None
            i += group.end()
        elif ch == "*":
            match = re.match(r"\*\s*\{\s*(\d{1,2})\s*\}\s*\{([^{}]*)\}", spec[i:])
            if not match:
                return None
            inner = _spec_columns(match.group(2))
            if inner is None:
                return None
            count += int(match.group(1)) * inner
            i += match.end()
        elif ch in "| \t\n":
            i += 1
        else:
            return None
    return count


def is_safe_table(latex: str) -> bool:
    """True when the table is exactly one allowed ``tabular`` that may be written as it is."""
    text = clean_text(latex).strip()
    if not text or len(text) > MAX_TABLE_CHARS:
        return False
    if not text.startswith("\\begin{tabular}") or not text.endswith("\\end{tabular}"):
        return False
    used = _check(text, TABLE_COMMANDS, TABLE_ENVIRONMENTS, math=False)
    if used != ["tabular"]:
        return False
    spec = re.match(r"\\begin\{tabular\}\s*\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}", text)
    if not spec:
        return False
    columns = _spec_columns(spec.group(1))
    parsed = parse_latex_table(text)
    if not columns or parsed is None or parsed.width > columns or len(parsed.rows) > MAX_TABLE_ROWS:
        return False
    return True


# ── Writer ───────────────────────────────────────────────────────────────────


def _fields_lines(fields: Mapping[str, Any], language: str) -> tuple[list[str], list[str]]:
    """Form-field lines ("Label: value") and checkbox lines ("Group: ☒ Label"), from the forms
    agent's helpers in fields_export when they exist, else read directly from the stored lists."""
    from . import fields_export

    form_lines = getattr(fields_export, "form_lines", None)
    checkbox_lines = getattr(fields_export, "checkbox_lines", None)
    labels = Labels(language)
    try:
        forms = list(form_lines(fields, labels)) if callable(form_lines) else None
    except Exception:  # noqa: BLE001 - key information never breaks the document's export
        forms = None
    try:
        boxes = list(checkbox_lines(fields, labels)) if callable(checkbox_lines) else None
    except Exception:  # noqa: BLE001
        boxes = None
    if forms is None:
        forms = [
            f"{' '.join(clean_text(f.get('label')).split())}: {' '.join(clean_text(f.get('value')).split())}"
            for f in fields.get("form_fields") or []
            if isinstance(f, Mapping)
        ]
    if boxes is None:
        boxes = []
        for box in fields.get("checkboxes") or []:
            if not isinstance(box, Mapping) or not clean_text(box.get("label")).strip():
                continue
            line = f"{'☒' if box.get('checked') is True else '☐'} {' '.join(clean_text(box.get('label')).split())}"
            group = " ".join(clean_text(box.get("group")).split())
            boxes.append(f"{group}: {line}" if group else line)
    return [str(x) for x in forms if str(x).strip()], [str(x) for x in boxes if str(x).strip()]


def _form_label(key: str, language: str) -> str:
    from . import fields_export

    getter = getattr(fields_export, "form_label", None)
    if callable(getter):
        try:
            return str(getter(Labels(language), key))
        except Exception:  # noqa: BLE001 - fall back to our own words
            pass
    return _LABELS[language].get(key, "")


class _Writer:
    def __init__(self, language: str) -> None:
        self.t = Labels(language)
        self.words = _LABELS[self.t.lang]
        self.esc = _Escaper()
        self.out: list[str] = []

    # tables ------------------------------------------------------------------

    def _tabular(self, rows: list[list[str]], header_rows: int = 1, widths: list[float] | None = None) -> None:
        """A plain tabular of already-escaped cells, split into parts of MAX_TABLE_ROWS rows (the
        header repeated), so it never runs off the page."""
        if not rows:
            return
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        if widths is None:
            longest = max(len(c) for r in rows for c in r) if rows else 0
            total = sum(max(len(r[c]) for r in rows) for c in range(width))
            if longest <= 25 and total <= 70:
                spec = "|" + "|".join("l" * width) + "|"
            else:
                share = 0.92 / width
                spec = "|" + "|".join(f"p{{{share:.3f}\\linewidth}}" for _ in range(width)) + "|"
        else:
            spec = "|" + "|".join(f"p{{{w:.3f}\\linewidth}}" for w in widths) + "|"
        head = rows[:header_rows]
        body = rows[header_rows:]
        parts = [body[i : i + MAX_TABLE_ROWS] for i in range(0, len(body), MAX_TABLE_ROWS)] or [[]]
        for part in parts:
            lines = ["\\begin{center}", f"\\begin{{tabular}}{{{spec}}}", "\\hline"]
            for r in head:
                lines.append(" & ".join(f"\\textbf{{{c}}}" if c else "" for c in r) + " \\\\")
            if head:
                lines.append("\\hline")
            for r in part:
                lines.append(" & ".join(r) + " \\\\")
            lines += ["\\hline", "\\end{tabular}", "\\end{center}", ""]
            self.out.extend(lines)

    def table(self, latex: str) -> None:
        if is_safe_table(latex):
            self.out += ["\\begin{center}", clean_text(latex).strip(), "\\end{center}", ""]
            return
        parsed = parse_latex_table(latex)
        if parsed is not None and parsed.width:
            rows = [[self.esc.text(c) for c in row] for row in parsed.rows]
            self._tabular(rows, header_rows=parsed.header_rows())
            return
        self.paragraph(latex, style="\\small\\ttfamily ")

    # blocks ------------------------------------------------------------------

    def paragraph(self, text: str, *, style: str = "") -> None:
        body = self.esc.paragraph(text)
        if body:
            self.out += [f"{{{style}{body}\\par}}" if style else body, ""]

    def heading(self, command: str, text: str) -> None:
        title = self.esc.text(text)
        if title.strip():
            self.out += [f"\\{command}*{{{title}}}", ""]

    def formula(self, latex: str) -> None:
        if is_safe_formula(latex):
            self.out += ["\\[", _formula_body(latex), "\\]", ""]
            return
        body = self.esc.text(latex)
        if body:
            self.out += [f"\\noindent\\texttt{{{body}}}\\par", ""]

    def picture(self, element: Mapping[str, Any]) -> None:
        w = self.words
        parts = [f"\\textbf{{{self.esc.text(w['picture'])}}}"]
        description = self.esc.paragraph(element.get("description"))
        if description:
            parts.append(f"\\textit{{{self.esc.text(w['description'])}:}} {description}")
        text = self.esc.paragraph(element_text(element))
        if text:
            parts.append(f"\\textit{{{self.esc.text(w['text_in_picture'])}:}} {text}")
        body = "\\par\n".join(parts)
        self.out += ["\\noindent\\fbox{\\parbox{0.95\\linewidth}{%", body + "}}", ""]

    def items(self, texts: list[str]) -> None:
        entries = [self.esc.paragraph(t) for t in texts]
        entries = [e for e in entries if e]
        if entries:
            self.out += ["\\begin{itemize}", *(f"\\item {e}" for e in entries), "\\end{itemize}", ""]

    def page(self, page: Mapping[str, Any]) -> None:
        pending: list[str] = []
        for element in page.get("elements") or []:
            kind = element.get("type")
            text = element_text(element).strip()
            if raw_type(element) == "list-item" and kind in (None, "Text") and text:
                pending.append(text)
                continue
            if pending:
                self.items(pending)
                pending = []
            if kind == "Picture":
                self.picture(element)
            elif not text:
                continue
            elif kind == "Title":
                self.heading("section", text)
            elif kind == "Section-header":
                self.heading("subsection", text)
            elif kind == "Caption":
                body = self.esc.paragraph(text)
                self.out += [f"\\textit{{{body}}}", ""]
            elif kind == "Table":
                self.table(text)
            elif kind == "Formula":
                self.formula(text)
            elif raw_type(element) in ("page-header", "page-footer", "footnote"):
                self.paragraph(text, style="\\footnotesize ")
            else:
                self.paragraph(text)
        if pending:
            self.items(pending)

    # key information ---------------------------------------------------------

    def _pairs(self, lines: Iterable[str]) -> list[list[str]]:
        rows = []
        for line in lines:
            label, sep, value = line.partition(": ")
            if not sep or label[:1] in _UNCHECKED + _CHECKED:
                label, value = "", line
            rows.append([self.esc.text(label), self.esc.text(value)])
        return rows

    def key_information(self, fields: Mapping[str, Any]) -> None:
        from .fields_export import has_line_items, key_rows, line_item_headers, line_item_rows

        t, w = self.t, self.words
        self.heading("section", w["key_information"])
        rows = [[self.esc.text(t("col_field")), self.esc.text(t("col_value"))]]
        for row in key_rows(fields, t):
            value = self.esc.text(row.value) if row.found else f"\\textit{{{self.esc.text(w['not_found'])}}}"
            rows.append([self.esc.text(row.field), value])
        if len(rows) > 1:
            self._tabular(rows, widths=[0.35, 0.57])
        if has_line_items(fields):
            self.heading("subsection", w["line_items"])
            head = [self.esc.text(h) for h in line_item_headers(t)]
            body = [[self.esc.text("" if c is None else c) for c in row] for row in line_item_rows(fields)]
            share = 0.92 / max(1, len(head))
            self._tabular([head] + body, widths=[share] * len(head))
        forms, boxes = _fields_lines(fields, t.lang)
        if forms:
            self.heading("subsection", _form_label("form_fields", t.lang))
            self._tabular(self._pairs(forms), header_rows=0, widths=[0.35, 0.57])
        if boxes:
            self.heading("subsection", _form_label("checkboxes", t.lang))
            self._tabular(self._pairs(boxes), header_rows=0, widths=[0.35, 0.57])
            note = _form_label("checkbox_note", t.lang)
            if note:
                self.paragraph(note, style="\\small\\itshape ")


def to_latex(
    job: Mapping[str, Any], result: Mapping[str, Any], name: str, language: str = "en",
    fields: Mapping[str, Any] | None = None,
) -> str:
    writer = _Writer(language)
    title = writer.esc.text(name) or "document"
    if fields is not None:
        writer.key_information(fields)
        writer.out += ["\\clearpage", ""]
    pages = list(result.get("pages") or [])
    for n, page in enumerate(pages):
        if n:
            writer.out += ["\\clearpage", ""]
        writer.out += [f"% Page {page_label(page)}", ""]
        writer.page(page)
    body = "\n".join(writer.out).rstrip() + "\n"
    head = [
        "% " + _comment(writer.words["generated_by"].format(name=clean_text(name))),
    ]
    if writer.esc.dropped:
        head.append("% " + writer.words["dropped"])
    head += [
        "\\documentclass[11pt]{article}",
        *PACKAGES,
        "\\setlength{\\parindent}{0pt}",
        "\\setlength{\\parskip}{0.6em}",
        f"\\title{{{title}}}",
        "\\author{}",
        "\\date{}",
        "\\begin{document}",
        "\\maketitle",
        "",
    ]
    return "\n".join(head) + "\n" + body + "\n\\end{document}\n"


def _comment(text: str) -> str:
    """Text safe inside a ``%`` comment: one line, ASCII printable only."""
    return "".join(c if " " <= c <= "~" and c != "^" else "?" for c in " ".join(text.split()))


def write_tex(
    job: Mapping[str, Any], result: Mapping[str, Any], name: str, out, language: str = "en",
    fields: Mapping[str, Any] | None = None,
) -> None:
    out.write(to_latex(job, result, name, language, fields).encode("utf-8"))
