"""Export QA: turn the PDFs that Word and Excel saved (render_office.ps1) and the searchable-PDF
samples into PNG page images in qa/exports/screenshots/pages/, for looking at.

    backend/.venv/Scripts/python.exe qa/exports/render_pages.py

Needs pypdfium2 (a test-only package in backend/.venv).
"""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium

HERE = Path(__file__).resolve().parent
OUT = HERE / "screenshots" / "pages"
MAX_PAGES = 4


def render(pdf: Path, stem: str) -> list[Path]:
    written = []
    document = pdfium.PdfDocument(str(pdf))
    try:
        for index in range(min(len(document), MAX_PAGES)):
            image = document[index].render(scale=110 / 72).to_pil()
            target = OUT / f"{stem}-p{index + 1}.png"
            image.save(target, optimize=True)
            written.append(target)
    finally:
        document.close()
    return written


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    count = 0
    for pdf in sorted((HERE / "screenshots" / "office-pdf").glob("*.pdf")):
        count += len(render(pdf, pdf.name.removesuffix(".pdf").replace(".", "-")))
    for pdf in sorted((HERE / "samples").glob("*/*.pdf")):
        count += len(render(pdf, f"{pdf.stem}-searchable-pdf"))
    print(f"wrote {count} page images to {OUT.relative_to(HERE.parents[1])}")


if __name__ == "__main__":
    main()
