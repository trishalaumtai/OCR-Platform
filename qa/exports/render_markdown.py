"""Export QA: render the Markdown samples to HTML with markdown-it-py (CommonMark plus tables, with
raw HTML on, the way many viewers show it), so screenshot_html.mjs can screenshot them. A Markdown
ZIP (a document with pictures) is unpacked first so its images/ paths resolve.

    backend/.venv/Scripts/python.exe qa/exports/render_markdown.py

Needs markdown-it-py (a test-only package in backend/.venv).
"""

from __future__ import annotations

import html
import zipfile
from pathlib import Path

from markdown_it import MarkdownIt

HERE = Path(__file__).resolve().parent
OUT = HERE / "screenshots" / "markdown-html"
STYLE = ("body{font-family:Calibri,Arial,sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#243447}"
         "table{border-collapse:collapse}td,th{border:1px solid #D9E2EC;padding:4px 8px}img{max-width:100%}"
         "pre{background:#F5F7FA;padding:8px;overflow-x:auto}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    md = MarkdownIt("commonmark", {"html": True}).enable("table")
    count = 0
    for sample in sorted((HERE / "samples").glob("*/*")):
        if sample.suffix == ".md":
            text, folder = sample.read_text(encoding="utf-8"), OUT
            name = sample.stem
        elif sample.name.endswith("-md.zip"):
            name = sample.name.removesuffix(".zip")
            folder = OUT / name
            with zipfile.ZipFile(sample) as archive:
                archive.extractall(folder)  # our own sample: safe names (checked by the tests)
            text = next(folder.glob("*.md")).read_text(encoding="utf-8")
        else:
            continue
        body = md.render(text)
        page = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(name)} (Markdown)</title>"
                f"<style>{STYLE}</style></head><body>{body}</body></html>")
        (folder / f"{name}-markdown.html").write_text(page, encoding="utf-8")
        count += 1
    print(f"rendered {count} Markdown samples")


if __name__ == "__main__":
    main()
