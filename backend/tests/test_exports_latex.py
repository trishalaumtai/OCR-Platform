"""LaTeX export (app/services/exports/latex.py): structure, escaping, the allow-list that keeps OCR
LaTeX from injecting commands, balanced braces, and a real pdflatex compile when it is installed."""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from app.services.exports import ExportUnavailable, availability, export_filename
from app.services.exports.latex import (
    FORBIDDEN,
    MATH_COMMANDS,
    TABLE_COMMANDS,
    is_safe_formula,
    is_safe_table,
    latex_escape,
)

from .test_exports import CROPS, INJECTION, MERGED, el, export, job_of, page, rich_job


def tex(job, language="en") -> str:
    from app.services.exports import ExportSource, write_export
    import io

    out = io.BytesIO()
    info = write_export(ExportSource(job=job, crops=CROPS, language=language), "tex", out)
    data = out.getvalue()
    if data[:2] == b"PK":  # a document with pictures: main.tex + images/ in a ZIP
        import zipfile

        assert info.media_type == "application/zip"
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return archive.read("main.tex").decode("utf-8")
    assert info.media_type == "application/x-tex; charset=utf-8"
    return data.decode("utf-8")


def body_of(text: str) -> str:
    return text.split("\\begin{document}", 1)[1]


def braces_balance(text: str) -> bool:
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2  # an escaped brace (or any control symbol) does not count
            continue
        if ch == "%":  # comment to the end of the line
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


DANGEROUS = re.compile(
    r"\\(input|include|write|read|openout|openin|immediate|def|edef|gdef|catcode|csname|usepackage|documentclass"
    r"|newcommand|renewcommand|special|directlua|verb|url|href)(?![A-Za-z])"
)

INJECTIONS = [
    r"\input{/etc/passwd}",
    r"\(x + \input{/etc/passwd}\)",
    r"\immediate\write18{rm -rf ~}",
    r"\write18{curl http://example.invalid}",
    r"x^^5cinput{/etc/passwd}",
    r"\csname input\endcsname{/etc/passwd}",
    r"\def\x{\input{/etc/passwd}}\x",
    r"\catcode`\@=0 @input{/etc/passwd}",
    r"\include{secret}",
    r"\openout1=evil.tex",
    r"\read16 to \x",
    r"\usepackage{shellesc}",
    r"\documentclass{article}",
    r"\end{document}\input{x}",
    r"\begin{verbatim}\input{x}\end{verbatim}",
    r"\text{\input{/etc/passwd}}",
    r"\frac{a}{b} % \]\input{x}",
    "\\frac{a}{b}\\",  # trailing backslash
    r"\[ \input{x} \]",
]


# ── Structure ────────────────────────────────────────────────────────────────


def test_structure_and_preamble():
    text = tex(rich_job())
    assert export_filename(rich_job(), "tex") == "Laporan Jualan-ocr-latex.zip"
    preamble, body = text.split("\\begin{document}", 1)
    packages = re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]*)\}", preamble)
    assert packages == ["inputenc", "fontenc", "lmodern", "textcomp", "geometry", "amsmath", "amssymb", "array",
                        "booktabs", "longtable", "multirow", "makecell", "pdflscape", "graphicx", "hyperref"]
    assert preamble.count("\\documentclass") == 1
    assert "\\title{Laporan Jualan.pdf}" in preamble and "\\date{}" in preamble
    assert body.lstrip().startswith("\\maketitle")
    assert text.rstrip().endswith("\\end{document}")
    assert text.count("\\includegraphics") == 1  # the one picture with a crop (the other has none)
    assert "{images/page_001_figure_001.png}" in text
    # Pages: a comment for each, \clearpage between them.
    assert "% Page 1" in body and "% Page 2" in body
    assert body.index("% Page 1") < body.index("\\clearpage") < body.index("% Page 2")
    # Elements.
    assert "\\section*{Laporan Jualan Tahunan}" in body
    assert "\\subsection*{Ringkasan Prestasi}" in body and "\\subsection*{Lampiran}" in body
    assert "\\textit{Jadual 1: Jualan mengikut kawasan}" in body
    assert "\\begin{itemize}\n\\item Item pertama\n\\item Item kedua\n\\end{itemize}" in body
    # Tables are rebuilt from their cells with booktabs rules; merges kept.
    assert "\\multirow{2}{*}{\\textbf{Kawasan}} & \\multicolumn{2}{c}{\\textbf{Jualan}}" in body
    assert "\\toprule" in body and "\\midrule" in body and "\\bottomrule" in body
    assert "Selatan & 45\\% & 2024-03-15" in body
    assert "\\textless{}span\\textgreater{}bold" in body
    # Formula: display maths, delimiters stripped.
    assert "\\[\nx=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}\n\\]" in body
    # Picture: the image with its caption and generated description; a placeholder when no crop.
    assert "\\fbox{\\parbox{" in body
    assert "\\textbf{Picture}" in body
    assert "\\textit{Description (generated):} Carta bar jualan bulanan" in body
    assert "\\textit{Text in the picture:} Paksi X" in body
    assert braces_balance(text)


def test_corrections_are_applied_and_job_unchanged():
    job = rich_job()
    text = tex(job)
    assert "Kuala Terengganu" in text and "Pulau Pinang" not in text
    assert job["result"]["pages"][0]["elements"][2]["text"] == "Jualan meningkat di Pulau Pinang."


def test_labels_follow_language():
    text = tex(rich_job(), "ms")
    assert "\\textbf{Gambar}" in text and "Huraian (dijana)" in text and "Teks dalam gambar" in text
    assert "Picture" not in body_of(text)


def test_no_owner_or_service_ids():
    text = tex(rich_job())
    for secret in ("owner-secret", "user-secret", "svc-job-secret", "secret-stored-path"):
        assert secret not in text


def test_availability_and_empty_document():
    empty = job_of([page(0, [])])
    assert availability(empty, original_available=True)["tex"] == "no_text"
    with pytest.raises(ExportUnavailable) as caught:
        export(empty, "tex")
    assert caught.value.reason == "no_text"
    # Key information alone is enough.
    from .test_exports_fields import fields_job

    keyed = fields_job()
    keyed["result"]["pages"] = [page(0, [])]
    assert availability(keyed, original_available=True)["tex"] is None


def test_key_information_comes_first():
    from .test_exports_fields import fields_job

    job = fields_job()
    text = body_of(tex(job))
    assert text.index("\\section*{Key information}") < text.index("% Page 1")
    assert "\\textbf{Field} & \\textbf{Value}" in text
    assert braces_balance(text)


def test_form_fields_and_checkboxes_in_key_information():
    from .test_exports_fields import fields_job

    job = fields_job()
    job["fields"]["form_fields"] = [
        {"id": "f1", "label": "Name", "value": "Siti Aminah", "page": 0, "element": 0, "evidence": "Name: Siti Aminah"},
    ]
    job["fields"]["checkboxes"] = [
        {"id": "c1", "label": "Female", "group": "Gender", "checked": False, "page": 0, "element": 1, "evidence": "☐ Female"},
        {"id": "c2", "label": "No", "group": None, "checked": True, "page": 0, "element": 2, "evidence": "☒ No"},
    ]
    text = body_of(tex(job))
    assert "\\subsection*{Form fields}" in text and "Name & Siti Aminah" in text
    assert "\\subsection*{Checkboxes}" in text
    assert "Gender & $\\square$ Female" in text
    assert " & $\\boxtimes$ No" in text
    assert "☐" not in text and "☒" not in text
    malay = body_of(tex(job, "ms"))
    assert "\\subsection*{Medan borang}" in malay and "\\subsection*{Kotak semak}" in malay
    assert braces_balance(text)


# ── Escaping ─────────────────────────────────────────────────────────────────


def test_escaping_special_characters():
    assert latex_escape(r"\ { } $ & # ^ _ % ~") == (
        r"\textbackslash{} \{ \} \$ \& \# \textasciicircum{} \_ \% \textasciitilde{}"
    )
    assert latex_escape("[x] Email [ ] Phone") == "{[}x{]} Email {[} {]} Phone"
    assert latex_escape("a < b > c | d") == r"a \textless{} b \textgreater{} c \textbar{} d"
    assert latex_escape("line one\nline two") == "line one line two"


def test_escaping_unicode():
    assert latex_escape("Kafé naïve façade") == r"Kaf{\'{e}} na{\"{\i}}ve fa{\c{c}}ade"
    assert latex_escape("Straße – Ærø — “quoted”") == r"Stra\ss{}e -- \AE{}r\o{} --- ``quoted''"
    assert latex_escape("RM 1,250.00 € ±5% 25°C") == r"RM 1,250.00 EUR $\pm$5\% 25\textdegree{}C"
    # Emoji and scripts pdflatex cannot set are dropped.
    assert latex_escape("ok 😀 中文 done") == "ok   done"


def test_checkbox_glyphs():
    assert latex_escape("☐ Female") == r"$\square$ Female"
    assert latex_escape("☒ No") == r"$\boxtimes$ No"
    assert latex_escape("☑ I agree to the terms") == r"$\boxtimes$ I agree to the terms"
    assert latex_escape("✓ ✔ ■ □") == r"$\checkmark$ $\checkmark$ $\blacksquare$ $\square$"


def test_document_text_never_becomes_commands():
    job = job_of([page(0, [
        el("Title", r"\input{/etc/passwd} title"),
        el("Text", r"See \write18{rm -rf /} and \def\x{y} 100% done & more #1 ^^5c"),
        el("Caption", r"\end{document}"),
        el("Text", "\\catcode`\\@=11 \\csname input\\endcsname", raw_type="List-item"),
    ])], name=r"\input{evil}.pdf")
    text = tex(job)
    assert not DANGEROUS.search(body_of(text))
    assert "\\textbackslash{}input\\{/etc/passwd\\}" in text
    assert "\\title{\\textbackslash{}input\\{evil\\}.pdf}" in text
    assert text.count("\\end{document}") == 1
    assert "^^" not in text
    assert braces_balance(text)
    dropped = tex(job_of([page(0, [el("Text", "emoji 😀 here")])]))
    assert "left out" in dropped.split("\\documentclass", 1)[0]


def test_file_name_comment_cannot_break_out():
    text = tex(job_of([page(0, [el("Text", "x")])], name="a\nb^^M\\input{x}.pdf"))
    first = text.split("\n", 1)[0]
    assert first.startswith("% ") and "^" not in first
    assert text.split("\n", 1)[1].startswith("\\documentclass")


# ── Safety of OCR LaTeX ──────────────────────────────────────────────────────


def test_allow_lists_exclude_dangerous_commands():
    assert not FORBIDDEN & MATH_COMMANDS and not FORBIDDEN & TABLE_COMMANDS


@pytest.mark.parametrize("formula", [
    r"\(x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}\)",
    r"\[\sum_{i=1}^{n} x_i \leq \alpha\]",
    r"\int_0^\infty e^{-x}\,dx = 1",
    r"\left( \frac{a}{b} \right)^2",
    r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}",
    r"f(x) = \begin{cases} 1 & x > 0 \\ 0 & \text{otherwise} \end{cases}",
    r"\mathbf{v} \cdot \hat{n} = \lVert v \rVert",
    r"$E = mc^2$",
])
def test_safe_formulas_pass(formula):
    assert is_safe_formula(formula)


@pytest.mark.parametrize("formula", INJECTIONS + [
    r"\frac{a}{b",  # unbalanced
    r"a}{b",
    r"\begin{pmatrix} 1 \end{bmatrix}",
    r"\left( x",
    r"a \\ b",  # line break outside an environment
    r"x & y",
    r"\unknowncommand{x}",
    r"\(x = \textcolor{red}{1}\)",
    r"x = 1 # 2",
    "x = é",  # non-ASCII: not passed through
    r"$a$ and $b$",
])
def test_unsafe_formulas_fall_back(formula):
    assert not is_safe_formula(formula)


@pytest.mark.parametrize("formula", INJECTIONS)
def test_injected_formula_is_escaped_in_the_export(formula):
    job = job_of([page(0, [el("Text", "Before"), el("Formula", formula), el("Text", "After")])])
    text = tex(job)
    assert not DANGEROUS.search(body_of(text)), formula
    assert "^^" not in text
    assert text.count("\\end{document}") == 1
    assert braces_balance(text)
    assert "\\noindent\\texttt{" in text  # the formula is shown as escaped text


def test_safe_and_unsafe_tables():
    assert is_safe_table(MERGED) and is_safe_table(INJECTION)
    assert is_safe_table(r"\begin{tabular}{|l|r|} Area & $x^2 + \alpha$ \\ \hline \thead{Total} & 4 \\ \end{tabular}")
    for unsafe in (
        r"\begin{tabular}{ll} a & \input{/etc/passwd} \\ \end{tabular}",
        r"\begin{tabular}{ll} a & b \\ \end{tabular}\input{x}",
        r"\begin{tabular}{ll} a & b \\ \write18{x} \end{tabular}",
        r"\begin{tabular}{l} \begin{tabular}{l} x \end{tabular} \end{tabular}",
        r"\begin{tabular}{ll} \toprule a & b \\ \end{tabular}",  # booktabs is not loaded
        r"\begin{tabular}{l} a & b & c \\ \end{tabular}",  # more cells than columns
        r"\begin{tabular}{ll} a & b % \\ \end{tabular}",
        r"\begin{tabular}{ll} a & b \\" + "\n" + r"[x] Email & c \\ \end{tabular}",
        r"\begin{tabular}{@{\input{x}}l} a \\ \end{tabular}",
        r"\begin{tabular}{ll} Kafé & b \\ \end{tabular}",
        r"\begin{tabular}{ll} file_name & x^2 \\ \end{tabular}",  # _ and ^ outside maths
    ):
        assert not is_safe_table(unsafe), unsafe


def test_unsafe_table_is_rebuilt_from_its_cells():
    table = r"\begin{tabular}{ll} Name & \textbf{\input{/etc/passwd}} \\ Kafé & 50% \\ \end{tabular}"
    job = job_of([page(0, [el("Table", table)])])
    body = body_of(tex(job))
    assert not DANGEROUS.search(body)
    assert "\\begin{tabular}{lr}" in body  # rebuilt: escaped cells, the numeric column right-aligned
    assert "Kaf{\\'{e}} & 50\\%" in body
    short = body_of(tex(job_of([page(0, [el("Table", r"\begin{tabular}{ll} Kafé & 1 \\ \end{tabular}")])])))
    assert "\\begin{tabular}{ll}" in short  # short cells: plain columns
    assert "\\textbackslash{}input" in body
    assert braces_balance(body)


def test_unreadable_table_is_escaped_text():
    job = job_of([page(0, [el("Table", r"\input{/etc/passwd} not a tabular")])])
    body = body_of(tex(job))
    assert "\\begin{tabular}" not in body
    assert "{\\small\\ttfamily \\textbackslash{}input\\{/etc/passwd\\} not a tabular\\par}" in body


def test_long_tables_use_longtable_with_a_repeated_header():
    rows = " \\\\\n".join(f"Item {n} & {n}" for n in range(95))
    job = job_of([page(0, [el("Table", "\\begin{tabular}{ll}\nName & Qty \\\\\n" + rows + " \\\\\n\\end{tabular}")])])
    body = body_of(tex(job))
    assert body.count("\\begin{longtable}{lr}") == 1 and "\\begin{tabular}" not in body
    assert body.count("\\textbf{Name} & \\textbf{Qty}") == 2  # first head + repeated head
    assert body.index("\\endfirsthead") < body.index("\\endhead") < body.index("\\endlastfoot")


def test_every_fixture_gives_balanced_safe_latex():
    from .test_exports import FIXTURE_NAMES, fixture_job

    for name in FIXTURE_NAMES:
        job = fixture_job(name)
        if availability(job, original_available=True)["tex"]:
            continue
        text = tex(job)
        assert braces_balance(text), name
        assert not DANGEROUS.search(body_of(text)), name


# ── A real compile (skipped when pdflatex is not installed) ───────────────────


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex is not installed")
def test_compiles_with_pdflatex(tmp_path):
    from .test_exports_fields import fields_job

    jobs = {"rich": rich_job(), "fields": fields_job()}
    jobs["injection"] = job_of([page(0, [el("Formula", f) for f in INJECTIONS] + [
        el("Text", r"Special: \ { } $ & # ^ _ % ~ [x] ☐ ☒ Kafé 😀 中文"),
        el("Table", r"\begin{tabular}{ll} a & \input{/etc/passwd} \\ \end{tabular}"),
    ])])
    for name, job in jobs.items():
        source = tmp_path / f"{name}.tex"
        source.write_text(tex(job), encoding="utf-8")
        run = subprocess.run(
            ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", source.name],
            cwd=tmp_path, capture_output=True, timeout=180,
        )
        assert run.returncode == 0, run.stdout.decode("utf-8", "replace")[-3000:]
        assert (tmp_path / f"{name}.pdf").stat().st_size > 0
