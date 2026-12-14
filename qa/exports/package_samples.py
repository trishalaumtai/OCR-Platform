"""Export QA: bundle the samples into one ZIP to hand round: the files sorted by format, preview
images (Word and Excel pages as printed by Office, HTML screenshots), and a README saying what
each synthetic document is.

    backend/.venv/Scripts/python.exe qa/exports/package_samples.py [target.zip]

Run run_export_qa.py, render_office.ps1, render_pages.py, render_markdown.py and
screenshot_html.mjs first. Every document is synthetic (backend/tests/exports/fixtures.py).
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from tests.exports.fixtures import fixture  # noqa: E402

ROOT = "OCR-export-samples"
FORMAT_FOLDERS = {
    ".docx": "01-Word", ".pdf": "02-Searchable-PDF", ".xlsx": "03-Excel", ".txt": "04-Plain-text",
    ".md": "05-Markdown", ".csv": "06-CSV", ".json": "07-JSON", ".html": "08-HTML", ".tex": "09-LaTeX",
}
ZIP_FOLDERS = {"-md": "05-Markdown", "-tex": "09-LaTeX", "-csv": "06-CSV", "": "10-Pictures"}


def folder_for(path: Path) -> str:
    if path.suffix == ".zip":
        for marker, folder in ZIP_FOLDERS.items():
            if path.stem.endswith(marker):
                return folder
    return FORMAT_FOLDERS.get(path.suffix, "99-Other")


def readme(ids: list[str]) -> str:
    lines = [
        "OCR Platform: export samples",
        "============================",
        "",
        "Every file here was exported from a synthetic test document (made up for testing; no real",
        "or client documents). Each document was exported in every format it supports; a format is",
        "missing for a document when it does not apply (for example Excel or CSV without a table).",
        "",
        "EXPORT_TEST_REPORT.md: what was tested, how, the results and the known limitations.",
        "",
        "Folders",
        "  01-Word ... 10-Pictures   the exported files, one folder per format",
        "  presets/                  Word, Excel and HTML in each style: Professional, Minimal, Original",
        "  previews/office/          Word and Excel pages, printed to PDF by Microsoft Office, as images",
        "                            (Excel pages show on US Letter: this PC's Excel prints every",
        "                            workbook on Letter; the files themselves are set to A4)",
        "  previews/html/            HTML (and Markdown, rendered) in Chrome, desktop and phone width",
        "",
        "LaTeX and Markdown of a document with pictures are ZIPs (the main file plus an images folder).",
        "Searchable PDF adds an invisible text layer to the original scan. These test documents have",
        "no real scan, so their PDFs use a stand-in page (grey bars): the page looks blank-ish, but",
        "the recognised text is there to search, select and copy (try Ctrl+F).",
        "",
        "Test documents",
    ]
    for fid in ids:
        lines.append(f"  {fid}  {fixture(fid).title}")
    return "\n".join(lines) + "\n"


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OCR-export-samples.zip"
    samples = HERE / "samples"
    ids = sorted(p.name for p in samples.iterdir() if p.is_dir() and p.name.startswith("T"))
    count = 0
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{ROOT}/README.txt", readme(ids))
        report = HERE / "EXPORT_TEST_REPORT.md"
        if report.exists():
            archive.write(report, f"{ROOT}/EXPORT_TEST_REPORT.md")
        for fid in ids:
            for file in sorted((samples / fid).iterdir()):
                archive.write(file, f"{ROOT}/{folder_for(file)}/{file.name}")
                count += 1
        for file in sorted((samples / "presets").iterdir()):
            archive.write(file, f"{ROOT}/presets/{file.name}")
            count += 1
        for source, folder in ((HERE / "screenshots" / "pages", "previews/office"),
                               (HERE / "screenshots" / "html", "previews/html")):
            for file in sorted(source.glob("*.png")):
                archive.write(file, f"{ROOT}/{folder}/{file.name}")
                count += 1
    print(f"{count} files -> {target} ({target.stat().st_size / 2**20:.1f} MB)")


if __name__ == "__main__":
    main()
