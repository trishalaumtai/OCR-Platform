"""LaTeX (.tex): a standalone document for pdflatex, or a ZIP (``main.tex`` + ``images/``) when the
document has pictures.

- Engine: **pdflatex** (the default on TeX Live, MiKTeX and Overleaf). ``inputenc`` (utf8) + ``fontenc``
  (T1) + ``lmodern`` typeset English and Malay (Latin script, accents) fully. Characters pdflatex
  cannot set with these packages (emoji, Chinese, Tamil, ...) are left out and a comment at the top
  of the file says so; for such documents use the HTML, Word or JSON export (a xelatex/fontspec
  variant is not generated). ``geometry`` gives A4 with 2 cm margins.
- Packages: inputenc, fontenc, lmodern, textcomp, geometry, amsmath, amssymb, array, booktabs,
  longtable, multirow, makecell, pdflscape, graphicx and hyperref, nothing else.
- ``\\title`` is the document's name, then ``\\maketitle`` (no date). OCR pages are separated by
  ``\\clearpage`` with a ``% Page N`` comment.
- Title -> ``\\section*``; Section-header -> ``\\subsection*`` (``\\section*`` when the document has
  no Title); Text -> paragraph; list items -> ``itemize``; Caption -> ``\\textit{}`` paragraph (kept
  with the table that follows it); page headers/footers -> small text.
- Tables are rebuilt from the cells read by ``parse_latex_table``, every cell escaped: booktabs rules
  (``\\toprule``/``\\midrule``/``\\bottomrule``), merged cells as ``\\multicolumn``/``\\multirow``,
  numeric columns right-aligned, long text in wrapping ``p`` columns. More than ``MAX_TABLE_ROWS``
  body rows -> ``longtable`` (breaks across pages, header repeated). Very wide tables (more than
  ``WIDE_COLUMNS`` columns, or too much text for a portrait line) -> ``landscape`` (pdflscape).
  A table whose cells hold maths (``$``) is written as the OCR's own ``tabular`` instead, when it
  passes the safety check below; a table that cannot be read as a grid is written as escaped text.
- Formulas: ``\\[ ... \\]`` with the OCR's delimiters stripped, if the formula passes the safety
  check; otherwise an escaped ``\\texttt{}`` paragraph.
- Pictures: with a crop, ``\\includegraphics{images/page_001_figure_001.png}`` (the same names as
  the Extracted pictures export; the original PNG/JPEG bytes, other formats converted to PNG), sized
  from the picture's box and kept with its generated description (labelled "(generated)"). Without
  a crop: a framed placeholder with "Picture" and the description. A document with pictures is
  exported as a ZIP so every ``\\includegraphics`` file is next to ``main.tex``.
- Key information (when extracted) comes first: label/value tables for the fields, the line items,
  the form fields and the checkboxes.
- Labels the exporter adds are English or Malay. The user's corrections are applied.

Compilation is checked structurally by the tests (balanced braces and environments, allow-listed
commands, declared packages, every image present); a real pdflatex run happens only where pdflatex
is installed (``test_compiles_with_pdflatex``).

**Safety.** The LaTeX of formulas and tables comes from the OCR model and is untrusted: a scanned
page could contain ``\\input{/etc/passwd}`` or ``\\write18``. It is only passed through when every
command in it is on a small allow-list of maths and table commands (``is_safe_formula`` /
``is_safe_table``), environments are limited to a few maths/table ones, braces balance, and it has
no ``%``, ``#``, ``^^`` or non-ASCII characters. Anything else is escaped as plain text, where every
special character is neutralised (``latex_escape``). So ``\\input``, ``\\include``, ``\\write``,
``\\read``, ``\\openout``, ``\\immediate``, ``\\def``, ``\\catcode``, ``\\csname``, ``\\usepackage``,
``\\href``, ``\\url`` and ``\\documentclass`` are never emitted from document content. The only file
names written are the exporter's own (``images/page_NNN_figure_NNN.ext``).

Checkbox glyphs become ``$\\square$`` / ``$\\boxtimes$``.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from .common import (
    Labels,
    ParsedTable,
    clean_text,
    element_text,
    page_label,
    parse_latex_table,
    raw_type,
    strip_formula_delimiters,
    usable_bbox,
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
        "continued": "Continued on the next page",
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
        "continued": "Bersambung di halaman sebelah",
    },
}

PACKAGES = (
    r"\usepackage[utf8]{inputenc}",
    r"\usepackage[T1]{fontenc}",
    r"\usepackage{lmodern}",
    r"\usepackage{textcomp}",
    r"\usepackage[a4paper,margin=2cm]{geometry}",
    r"\usepackage{amsmath}",
    r"\usepackage{amssymb}",
    r"\usepackage{array}",
    r"\usepackage{booktabs}",
    r"\usepackage{longtable}",
    r"\usepackage{multirow}",
    r"\usepackage{makecell}",
    r"\usepackage{pdflscape}",
    r"\usepackage{graphicx}",
    r"\usepackage[hidelinks]{hyperref}",
)
# Commands the exporter's own markup uses (the structural tests check the file against this list).
OWN_COMMANDS = frozenset(
    "documentclass usepackage setlength parindent parskip title author date begin end maketitle clearpage "
    "section subsection textbf textit textsuperscript texttt ttfamily small footnotesize itshape noindent par "
    "item fbox parbox linewidth textheight centering includegraphics toprule midrule bottomrule cmidrule "
    "multicolumn multirow endfirsthead endhead endfoot endlastfoot raggedright raggedleft arraybackslash "
    "dimexpr tabcolsep relax nopagebreak smallskip begingroup endgroup textbackslash textasciicircum textasciitilde "
    "textless textgreater textbar ss ae AE o O oe OE l L dj DJ dh DH th TH i j textexclamdown "
    "textquestiondown S P pounds textcopyright textregistered textdegree guillemotleft guillemotright "
    "guilsinglleft guilsinglright ldots textbullet textperiodcentered texttrademark textordfeminine "
    "textordmasculine pm times div mu leq geq neq approx rightarrow leftarrow infty checkmark blacksquare "
    "square boxtimes H c k r u v b d t".split()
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
    "tabularnewline linebreak vline bfseries itshape normalfont small footnotesize begin end"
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
MAX_TABLE_ROWS = 40  # more body rows than this: longtable (breaks across pages, header repeated)
WIDE_COLUMNS = 8  # more columns than this (or too much text for a portrait line): landscape
PORTRAIT_CHARS = 95  # roughly what fits on an A4 portrait line in \small with 2 cm margins
LANDSCAPE_CHARS = 150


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


def has_pictures(result: Mapping[str, Any]) -> bool:
    """True when the document has a picture with a crop URL: the export is then a ZIP."""
    return any(
        e.get("type") == "Picture" and isinstance(e.get("image_url"), str) and e.get("image_url")
        for p in result.get("pages") or []
        for e in p.get("elements") or []
        if isinstance(e, Mapping)
    )


def _span_spec(widths: list[float] | None, c0: int, span: int, align: str) -> str:
    """Column spec of a ``\\multicolumn`` over columns c0..c0+span-1."""
    if widths is None:
        return align
    total = sum(widths[c0 : c0 + span])
    ragged = {"l": "\\raggedright", "c": "\\centering", "r": "\\raggedleft"}[align]
    return f">{{{ragged}\\arraybackslash}}p{{\\dimexpr {total:.3f}\\linewidth+{2 * (span - 1)}\\tabcolsep\\relax}}"


class _Writer:
    def __init__(self, language: str, files: Mapping[tuple[Any, int], str] | None = None) -> None:
        self.t = Labels(language)
        self.words = _LABELS[self.t.lang]
        self.esc = _Escaper()
        self.out: list[str] = []
        self.files = files or {}  # (page_number, index) -> "page_001_figure_001.png" in images/
        self.section = "subsection"

    # tables ------------------------------------------------------------------

    def grid(self, parsed: ParsedTable, header_rows: int | None = None, caption: str | None = None) -> None:
        """A booktabs table of the parsed cells (escaped here), merges kept; longtable when long,
        landscape when wide."""
        from .html import numeric_columns

        rows = parsed.rows
        if not rows or not parsed.width:
            return
        width = parsed.width
        head = parsed.header_rows() if header_rows is None else min(header_rows, len(rows))
        covered = parsed.covered()
        owner: dict[tuple[int, int], tuple[int, int, int, int]] = {}
        for merge in parsed.merges:
            r0, c0, r1, c1 = merge
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    owner[(r, c)] = merge
        numeric = numeric_columns(parsed, head)
        lengths = []
        for c in range(width):
            cells = [len(rows[r][c]) for r in range(len(rows)) if covered.get((r, c), False) is False]
            lengths.append(min(60, max(cells or [1])))
        total = sum(lengths) + 3 * width
        landscape = width > WIDE_COLUMNS or total > PORTRAIT_CHARS * 1.6
        limit = LANDSCAPE_CHARS if landscape else PORTRAIT_CHARS
        widths: list[float] | None = None
        if total > limit or max(lengths) > 30:
            weights = [min(40, max(4, n)) for n in lengths]
            room = max(0.5, 1 - 0.026 * width)
            widths = [room * w / sum(weights) for w in weights]
            spec = "".join(
                f">{{{'\\raggedleft' if c in numeric else '\\raggedright'}\\arraybackslash}}p{{{widths[c]:.3f}\\linewidth}}"
                for c in range(width)
            )
        else:
            spec = "".join("r" if c in numeric else "l" for c in range(width))

        def cell(r: int, c: int, header: bool) -> tuple[str, int]:
            """The cell's markup and how many columns it covers."""
            merge = covered.get((r, c), False)
            if merge is None:  # inside a merge started in an earlier row
                r0, c0, _r1, c1 = owner[(r, c)]
                span = c1 - c0 + 1
                return (f"\\multicolumn{{{span}}}{{{_span_spec(widths, c, span, 'l')}}}{{}}" if span > 1 else ""), span
            text = self.esc.text(rows[r][c])
            if header and text:
                text = f"\\textbf{{{text}}}"
            span = 1
            if merge:
                r0, c0, r1, c1 = merge
                span = c1 - c0 + 1
                if r1 > r0:
                    text = f"\\multirow{{{r1 - r0 + 1}}}{{{'=' if widths and span == 1 else '*'}}}{{{text}}}"
                if span > 1:
                    align = "c" if header else ("r" if c in numeric else "l")
                    text = f"\\multicolumn{{{span}}}{{{_span_spec(widths, c, span, align)}}}{{{text}}}"
            return text, span

        def row(r: int, header: bool) -> str:
            parts = []
            c = 0
            while c < width:
                text, span = cell(r, c, header)
                parts.append(text)
                c += span
            return " & ".join(parts) + " \\\\"

        def head_lines() -> list[str]:
            lines = ["\\toprule"]
            for r in range(head):
                lines.append(row(r, True))
                rules = [
                    f"\\cmidrule(lr){{{c0 + 1}-{c1 + 1}}}"
                    for r0, c0, r1, c1 in parsed.merges
                    if r0 == r and r1 == r and c1 > c0 and r < head - 1
                ]
                if rules:
                    lines.append("".join(rules))
            if head:
                lines.append("\\midrule")
            return lines

        body = [row(r, False) for r in range(head, len(rows))]
        size = "\\footnotesize" if landscape or width > 6 else "\\small"
        lines: list[str] = []
        if landscape:
            lines += ["\\begin{landscape}"]
        if caption:
            lines += [f"\\noindent\\textit{{{self.esc.text(caption)}}}\\par\\nopagebreak", ""]
        if len(body) > MAX_TABLE_ROWS:
            continued = self.esc.text(self.words["continued"])
            lines += ["\\begingroup", size, f"\\begin{{longtable}}{{{spec}}}", *head_lines(), "\\endfirsthead",
                      *head_lines(), "\\endhead",
                      f"\\midrule\\multicolumn{{{width}}}{{r}}{{\\footnotesize\\itshape {continued}}} \\\\",
                      "\\endfoot", "\\bottomrule", "\\endlastfoot", *body, "\\end{longtable}", "\\endgroup"]
        else:
            lines += ["\\begin{center}", size, f"\\begin{{tabular}}{{{spec}}}", *head_lines(), *body,
                      "\\bottomrule", "\\end{tabular}", "\\end{center}"]
        if landscape:
            lines += ["\\end{landscape}"]
        self.out += lines + [""]

    def _tabular(self, rows: list[list[str]], header_rows: int = 1, widths: list[float] | None = None) -> None:
        """Key-information tables: plain text cells (escaped by ``grid``)."""
        if not rows:
            return
        width = max(len(r) for r in rows)
        self.grid(ParsedTable([r + [""] * (width - len(r)) for r in rows]), header_rows=header_rows)

    def table(self, latex: str, caption: str | None = None) -> None:
        parsed = parse_latex_table(latex)
        maths = parsed is not None and any("$" in c or "\\" in c for r in parsed.rows for c in r)
        if (parsed is None or maths) and is_safe_table(latex):
            # Cells with maths: the OCR's own tabular (allow-listed) keeps them as maths.
            if caption:
                self.out += [f"\\noindent\\textit{{{self.esc.text(caption)}}}\\par\\nopagebreak", ""]
            self.out += ["\\begin{center}", clean_text(latex).strip(), "\\end{center}", ""]
            return
        if parsed is not None and parsed.width:
            self.grid(parsed, caption=caption)
            return
        if caption:
            self.out += [f"\\textit{{{self.esc.paragraph(caption)}}}", ""]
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

    def picture(self, element: Mapping[str, Any], file: str | None = None, caption: str | None = None) -> None:
        w = self.words
        notes = [f"\\textit{{{self.esc.paragraph(caption)}}}"] if caption and self.esc.paragraph(caption) else []
        description = self.esc.paragraph(element.get("description"))
        if description:
            notes.append(f"\\textit{{{self.esc.text(w['description'])}:}} {description}")
        text = self.esc.paragraph(element_text(element))
        if text:
            notes.append(f"\\textit{{{self.esc.text(w['text_in_picture'])}:}} {text}")
        if file:
            box = usable_bbox(element.get("bbox"))
            share = min(1.0, max(0.35, (box[2] - box[0]) * 1.1)) if box else 0.8
            lines = [
                "\\begin{center}",
                "\\begin{minipage}{\\linewidth}",
                "\\centering",
                f"\\includegraphics[width={share:.2f}\\linewidth,height=0.42\\textheight,keepaspectratio]{{images/{file}}}",
            ]
            if notes:
                lines += ["\\par\\smallskip", "{\\small\\raggedright " + "\\par\n".join(notes) + "\\par}"]
            lines += ["\\end{minipage}", "\\end{center}", ""]
            self.out += lines
            return
        parts = [f"\\textbf{{{self.esc.text(w['picture'])}}}"] + notes
        body = "\\par\n".join(parts)
        self.out += ["\\noindent\\fbox{\\parbox{0.95\\linewidth}{%", body + "}}", ""]

    def items(self, texts: list[str]) -> None:
        entries = [self.esc.paragraph(t) for t in texts]
        entries = [e for e in entries if e]
        if entries:
            self.out += ["\\begin{itemize}", *(f"\\item {e}" for e in entries), "\\end{itemize}", ""]

    def page(self, page: Mapping[str, Any]) -> None:
        pending: list[str] = []
        elements = list(page.get("elements") or [])
        caption_for_table: set[int] = set()
        used: set[int] = set()
        for index, element in enumerate(elements):
            if index in used:
                continue
            kind = element.get("type")
            text = element_text(element).strip()
            if raw_type(element) == "list-item" and kind in (None, "Text") and text:
                pending.append(text)
                continue
            if pending:
                self.items(pending)
                pending = []
            nxt = elements[index + 1] if index + 1 < len(elements) else None
            if kind == "Picture":
                file = self.files.get((page.get("page_number"), index))
                caption = None
                if file and isinstance(nxt, Mapping) and nxt.get("type") == "Caption" and element_text(nxt).strip():
                    caption = element_text(nxt).strip()  # kept with the image (never split from it)
                    used.add(index + 1)
                self.picture(element, file, caption)
            elif not text:
                continue
            elif kind == "Title":
                self.heading("section", text)
            elif kind == "Section-header":
                self.heading(self.section, text)
            elif kind == "Caption" and isinstance(nxt, Mapping) and nxt.get("type") == "Table" and element_text(nxt).strip():
                caption_for_table.add(index + 1)  # written with the table (kept on the same page)
            elif kind == "Caption":
                body = self.esc.paragraph(text)
                self.out += [f"\\textit{{{body}}}", ""]
            elif kind == "Table":
                caption = element_text(elements[index - 1]).strip() if index in caption_for_table else None
                self.table(text, caption)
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
            rows.append([label, value])
        return rows

    def key_information(self, fields: Mapping[str, Any]) -> None:
        from .fields_export import has_line_items, key_rows, line_item_headers, line_item_rows

        t, w = self.t, self.words
        self.heading("section", w["key_information"])
        rows = [[t("col_field"), t("col_value")]]
        for row in key_rows(fields, t):
            rows.append([row.field, row.value if row.found else w["not_found"]])
        if len(rows) > 1:
            self._tabular(rows)
        if has_line_items(fields):
            self.heading("subsection", w["line_items"])
            head = list(line_item_headers(t))
            body = [["" if c is None else str(c) for c in row] for row in line_item_rows(fields)]
            self._tabular([head] + body)
        forms, boxes = _fields_lines(fields, t.lang)
        if forms:
            self.heading("subsection", _form_label("form_fields", t.lang))
            self._tabular(self._pairs(forms), header_rows=0)
        if boxes:
            self.heading("subsection", _form_label("checkboxes", t.lang))
            self._tabular(self._pairs(boxes), header_rows=0)
            note = _form_label("checkbox_note", t.lang)
            if note:
                self.paragraph(note, style="\\small\\itshape ")


def to_latex(
    job: Mapping[str, Any], result: Mapping[str, Any], name: str, language: str = "en",
    fields: Mapping[str, Any] | None = None, files: Mapping[tuple[Any, int], str] | None = None,
) -> str:
    writer = _Writer(language, files)
    title = writer.esc.text(name) or "document"
    pages = list(result.get("pages") or [])
    if not any(e.get("type") == "Title" for p in pages for e in p.get("elements") or [] if isinstance(e, Mapping)):
        writer.section = "section"
    if fields is not None:
        writer.key_information(fields)
        writer.out += ["\\clearpage", ""]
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


def _image_files(result: Mapping[str, Any], crops: Mapping[str, bytes]) -> tuple[dict, list[tuple[str, bytes]]]:
    """(page_number, index) -> file name in images/, and the files to write. PNG and JPEG crops are
    kept as they are; other readable formats are converted to PNG (pdflatex reads PNG, JPEG, PDF)."""
    from .common import load_crop
    from .images import detect_crop, picture_refs

    names: dict[tuple[Any, int], str] = {}
    files: list[tuple[str, bytes]] = []
    for ref in picture_refs(result):
        url = ref.element.get("image_url")
        if not isinstance(url, str) or not url:
            continue
        crop = detect_crop(crops.get(url))
        if crop is None:
            continue
        if crop.ext in ("png", "jpg"):
            data, ext = crop.data, crop.ext
        else:
            converted = load_crop(crops, url)
            if converted is None:
                continue
            data, ext = converted.png, "png"
        name = f"{ref.stem}.{ext}"
        names[(ref.page_number, ref.index)] = name
        files.append((f"images/{name}", data))
    return names, files


def write_tex(
    job: Mapping[str, Any], result: Mapping[str, Any], name: str, out, language: str = "en",
    fields: Mapping[str, Any] | None = None, crops: Mapping[str, bytes] | None = None,
) -> bool:
    """Writes the .tex, or (document with pictures) a ZIP of ``main.tex`` and ``images/``. Returns
    True when it wrote a ZIP."""
    if not has_pictures(result):
        out.write(to_latex(job, result, name, language, fields).encode("utf-8"))
        return False
    import zipfile

    names, files = _image_files(result, crops or {})
    source = to_latex(job, result, name, language, fields, names)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("main.tex", source.encode("utf-8"))
        for path, data in files:
            archive.writestr(path, data, compress_type=zipfile.ZIP_STORED)
    return True
