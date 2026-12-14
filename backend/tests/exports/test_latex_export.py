"""LaTeX export over the T01–T24 fixtures: structural validation (no TeX engine is run here; the
optional real compile is ``tests/test_exports_latex.py::test_compiles_with_pdflatex``).

Checked for every fixture: one preamble and one document body, balanced braces and environments,
every package a command needs declared, ``\\usepackage`` only in the preamble, only known commands
(the exporter's own, plus the maths/table allow-lists for OCR LaTeX), no dangerous command, and in a
ZIP every ``\\includegraphics`` file present and a real image."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from app.services.exports import ExportUnavailable, availability, export_filename
from app.services.exports.latex import MATH_COMMANDS, OWN_COMMANDS, PACKAGES, TABLE_COMMANDS

from .fixtures import Fixture, all_fixtures, el, job_of, page
from .harness import export

FIXTURES = {f.id: f for f in all_fixtures()}

DANGEROUS = re.compile(
    r"\\(input|include|includeonly|write|write18|read|openout|openin|immediate|def|edef|gdef|xdef|let|catcode"
    r"|csname|usepackage|documentclass|newcommand|renewcommand|special|directlua|verb|url|href|ShellEscape)"
    r"(?![A-Za-z])"
)
# Packages each construct needs.
NEEDS = {
    r"\toprule": "booktabs", r"\midrule": "booktabs", r"\bottomrule": "booktabs", r"\cmidrule": "booktabs",
    r"\begin{longtable}": "longtable", r"\begin{landscape}": "pdflscape", r"\multirow": "multirow",
    r"\includegraphics": "graphicx", r"\thead": "makecell", r"\makecell": "makecell",
    r"\begin{pmatrix}": "amsmath", r"\square": "amssymb", r"\boxtimes": "amssymb", r"\checkmark": "amssymb",
    r"\textdegree": "textcomp",
}
KNOWN_ENVIRONMENTS = {"document", "center", "minipage", "itemize", "tabular", "longtable", "landscape"} | {
    "array", "matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix", "smallmatrix", "cases", "aligned",
    "gathered", "split",
}


def tex_files(data: bytes) -> tuple[str, dict[str, bytes]]:
    """(main .tex source, other files) for a plain .tex or a LaTeX ZIP."""
    if data[:2] != b"PK":
        return data.decode("utf-8"), {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        assert "main.tex" in names
        return archive.read("main.tex").decode("utf-8"), {n: archive.read(n) for n in names if n != "main.tex"}


def strip_comments(text: str) -> str:
    return re.sub(r"(?<!\\)%[^\n]*", "", text)


def braces_balance(text: str) -> bool:
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def validate_latex(data: bytes) -> str:
    """Structural checks; returns the main source."""
    source, files = tex_files(data)
    assert source.count("\\documentclass") == 1 and source.count("\\begin{document}") == 1
    assert source.count("\\end{document}") == 1 and source.rstrip().endswith("\\end{document}")
    preamble, body = source.split("\\begin{document}", 1)
    # The only comments are the header lines and "% Page N" markers.
    for line in source.splitlines():
        if line.startswith("%"):
            assert line.isascii() and "^" not in line
    clean = strip_comments(body)
    assert braces_balance(strip_comments(source)), "unbalanced braces"
    # Environments balance.
    stack: list[str] = ["document"]  # opened at the end of the preamble
    for kind, name in re.findall(r"\\(begin|end)\{([A-Za-z*]+)\}", clean):
        assert name in KNOWN_ENVIRONMENTS, name
        if kind == "begin":
            stack.append(name)
        else:
            assert stack and stack.pop() == name, f"\\end{{{name}}} does not close the open environment"
    assert stack == [], stack
    # Packages: only in the preamble, every needed one declared.
    assert "\\usepackage" not in body
    declared = set(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]*)\}", preamble))
    assert declared == {re.search(r"\{([^}]*)\}$", p).group(1) for p in PACKAGES}
    for construct, package in NEEDS.items():
        if construct in clean:
            assert package in declared, (construct, package)
    # Commands: only known ones, never a dangerous one.
    assert not DANGEROUS.search(clean), DANGEROUS.search(clean).group(0)
    allowed = OWN_COMMANDS | TABLE_COMMANDS | MATH_COMMANDS
    unknown = {w for w in re.findall(r"\\([A-Za-z]+)", clean) if w not in allowed}
    assert not unknown, unknown
    # Display maths: only allow-listed commands inside \[ ... \].
    for maths in re.findall(r"\\\[\n(.*?)\n\\\]", clean, re.S):
        assert {w for w in re.findall(r"\\([A-Za-z]+)", maths)} <= MATH_COMMANDS
    # Images: every file is in the ZIP, under images/, and is an image.
    graphics = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]*)\}", clean)
    for name in graphics:
        assert re.fullmatch(r"images/page_\d{3}_figure_\d{3}(_\d+)?\.(png|jpg)", name), name
        assert name in files, f"{name} missing from the ZIP"
        assert files[name][:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"\xff\xd8\xff\xdb") or \
            files[name][:3] == b"\xff\xd8\xff"
    assert set(files) == set(graphics), "files in the ZIP that the .tex does not use"
    return source


def body(source: str) -> str:
    return source.split("\\begin{document}", 1)[1]


CASES = [fid for fid, f in FIXTURES.items() if availability(f.job, original_available=False)["tex"] is None]


@pytest.mark.parametrize("fid", CASES)
def test_every_fixture_is_structurally_valid(fid):
    fixture = FIXTURES[fid]
    data, info = export(fixture, "tex")
    source = validate_latex(data)
    if fixture.pictures:
        assert data[:2] == b"PK" and info.media_type == "application/zip"
        assert info.filename.endswith("-ocr-latex.zip") and info.filename == export_filename(fixture.job, "tex")
    else:
        assert info.media_type.startswith("application/x-tex") and info.filename.endswith("-ocr.tex")
    for heading in fixture.headings:
        assert heading.split(":")[0].split(".")[0] in source or fid == "T24"


def test_empty_document_is_refused():
    with pytest.raises(ExportUnavailable):
        export(FIXTURES["T21"], "tex")


def test_titles_and_sections():
    text = body(validate_latex(export(FIXTURES["T09"], "tex")[0]))
    assert "\\section*{Chapter 3: The Water Cycle}" in text and "\\subsection*{3.1 Evaporation}" in text
    # No Title in the document: section headers are top-level sections.
    flow = body(validate_latex(export(FIXTURES["T11"], "tex")[0]))
    assert "\\section*{Leave application process}" in flow


def test_booktabs_merges_and_numeric_alignment():
    text = body(validate_latex(export(FIXTURES["T05"], "tex")[0]))
    assert "\\begin{tabular}{lrrrr}" in text
    assert "\\multirow{2}{*}{\\textbf{Region}} & \\multicolumn{2}{c}{\\textbf{Sales (units)}}" in text
    assert "\\cmidrule(lr){2-3}\\cmidrule(lr){4-5}" in text
    assert "\\multicolumn{3}{l}{Total} & 152,600.00 & 171,500.00 \\\\" in text
    assert text.index("\\toprule") < text.index("\\midrule") < text.index("\\bottomrule")


def test_caption_kept_with_its_table():
    text = body(validate_latex(export(FIXTURES["T03"], "tex")[0]))
    assert "\\noindent\\textit{Table 1: Statement of profit or loss}\\par\\nopagebreak" in text
    assert text.index("Table 1: Statement") < text.index("\\begin{tabular}")
    assert "Cost of sales & (742,118.25) & (655,400.10)" in text


def test_long_tables_are_longtables():
    text = body(validate_latex(export(FIXTURES["T04"], "tex")[0]))
    assert text.count("\\begin{longtable}") == 3 and "\\begin{tabular}" not in text
    assert text.count("\\endhead") == 3 and "Continued on the next page" in text
    assert "REF-000001" in text and "REF-000300" in text


def test_wide_tables_are_landscape():
    header = [f"Column {n}" for n in range(12)]
    rows = [header] + [[f"r{r}c{c}" for c in range(12)] for r in range(3)]
    latex = "\\begin{tabular}{" + "l" * 12 + "}\n" + "\n".join(" & ".join(r) + r" \\" for r in rows) + "\n\\end{tabular}"
    fixture = Fixture("wide", "wide", job_of([page(0, [el("Caption", "Wide table"), el("Table", latex)])], name="wide.pdf"))
    text = body(validate_latex(export(fixture, "tex")[0]))
    assert text.index("\\begin{landscape}") < text.index("Wide table") < text.index("\\end{landscape}")
    assert "\\footnotesize" in text


def test_formulas_stay_maths():
    text = body(validate_latex(export(FIXTURES["T08"], "tex")[0]))
    assert "\\[\nx=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}\n\\]" in text
    assert "\\[\nA=\\begin{pmatrix}1 & 2\\\\ 3 & 4\\end{pmatrix}\n\\]" in text
    assert text.count("\\[\n") == 4


def test_pictures_are_packaged_with_the_tex():
    data, info = export(FIXTURES["T23"], "tex")
    source, files = tex_files(data)
    assert sorted(files) == [f"images/page_00{p}_figure_00{n}.png" for p in (1, 2) for n in (1, 2, 3, 4)]
    for url, crop in FIXTURES["T23"].crops.items():
        assert crop in files.values()  # original bytes, not re-encoded
    text = body(validate_latex(data))
    # The document's caption and the generated description stay with the image.
    first = text[text.index("page_001_figure_001"):text.index("\\end{minipage}")]
    assert "\\textit{Photo 1: site visit, area A}" in first and "\\textit{Description (generated):} Photo 1" in first


def test_missing_crop_gives_a_placeholder_and_no_dangling_include():
    fixture = FIXTURES["T09"]
    lost = Fixture("lost", "lost", fixture.job, crops={})
    data, _ = export(lost, "tex")
    text = body(validate_latex(data))
    assert "\\includegraphics" not in text and "\\fbox{\\parbox{" in text and "\\textbf{Picture}" in text


def test_jpeg_crop_is_kept_as_jpeg():
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (60, 40), (10, 120, 200)).save(buffer, "JPEG")
    url = "/media/svc-qa-0001/picture_0.png"
    job = job_of([page(0, [el("Picture", "", image_url=url)])], name="photo.pdf")
    data, _ = export(Fixture("jpeg", "jpeg", job, crops={url: buffer.getvalue()}), "tex")
    source, files = tex_files(data)
    assert files == {"images/page_001_figure_001.jpg": buffer.getvalue()}
    validate_latex(data)


def test_malay_and_unicode():
    text = body(validate_latex(export(FIXTURES["T17"], "tex")[0]))
    assert "gotong-royong" in text and "Yuran ahli & 4,800.00" in text
    newsletter = validate_latex(export(FIXTURES["T16"], "tex")[0])
    assert "caf{\\'{e}}'s" in newsletter and "\\pounds{}4.50" in newsletter and "\\ldots{}" in newsletter
    mixed = validate_latex(export(FIXTURES["T18"], "tex")[0])
    assert "left out" in mixed.split("\\documentclass", 1)[0]  # Chinese/Tamil: noted, not silently lost
    assert "Z{\\\"{u}}rich" in mixed and "$\\pm$" in mixed


def test_key_information_tables():
    text = body(validate_latex(export(FIXTURES["T13"], "tex")[0]))
    assert text.index("\\section*{Key information}") < text.index("% Page 1")
    assert "\\textbf{Field} & \\textbf{Value}" in text and "INV-2026-0107" in text


def test_corrections_applied():
    text = validate_latex(export(FIXTURES["T20"], "tex")[0])
    assert "Meeting Minutes" in text and "Minuts" not in text and "Book venue & Chong" in text

