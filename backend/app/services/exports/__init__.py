"""Server-side exports of a finished OCR job (contract §2). Pure and synchronous: no FastAPI, no I/O
other than reading the stored upload (searchable PDF) and writing to the given stream. Callers run
``write_export`` in a worker thread. Corrections are applied here; the job is never mutated. Nothing
here logs document content or file names.

Formats: docx, pdf, xlsx, txt, md, csv, json, html, tex (LaTeX) and images (a ZIP of the picture crops). See each module's docstring for what the format contains and
its known limits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Mapping

from .common import (
    LANGUAGES,
    ExportUnavailable,
    Labels,
    collect_tables,
    document_name,
    drop_repeated,
    has_content,
    is_tiny_picture,
    normalise_language,
    number_figures,
    repair_table_headers,
    reviewed_result,
    safe_base,
    split_table_edges,
    tidy_for_export,
)

FORMATS = ("docx", "pdf", "xlsx", "txt", "md", "csv", "json", "html", "tex", "images")
BATCH_FORMATS = FORMATS

MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
    "html": "text/html; charset=utf-8",
    "tex": "application/x-tex; charset=utf-8",
    "zip": "application/zip",
    "images": "application/zip",
}

__all__ = [
    "BATCH_FORMATS",
    "FORMATS",
    "LANGUAGES",
    "ExportInfo",
    "ExportSource",
    "ExportUnavailable",
    "availability",
    "export_filename",
    "key_information_csv",
    "needed_crops",
    "table_count",
    "write_export",
]


@dataclass(frozen=True)
class ExportSource:
    job: dict
    original_path: Path | None = None
    crops: Mapping[str, bytes] = field(default_factory=dict)
    # Language of the labels the exporter adds ("Page 1 of 2", "Image description (generated)", ...):
    # "en" or "ms"; anything else falls back to "en". The document's own text is never translated.
    language: str = "en"
    # Presentation preset for Word, Excel and HTML (services/exports/style.py): "professional"
    # (default), "minimal" or "original". Never changes extracted values; other formats ignore it.
    style: str = "professional"
    # "leave_out" (default): page furniture repeated from an earlier page (running headers and
    # footers, page-number lines, the same logo) is written once (common.repeated_elements);
    # "keep": every page as the OCR read it. The JSON and PDF exports always keep everything.
    repeats: str = "leave_out"


@dataclass(frozen=True)
class ExportInfo:
    filename: str
    media_type: str


def _check_format(fmt: str) -> None:
    if fmt not in BATCH_FORMATS:
        raise ValueError(f"unknown export format: {fmt!r}")


def table_count(job: dict) -> int:
    """Every Table element in reading order, as the review page numbers them (CSV ``table=N`` and
    the xlsx sheet names use the same 1-based numbers), including tables that are not a grid."""
    return len(collect_tables(reviewed_result(job)))


def needed_crops(job: dict, fmt: str) -> list[str]:
    """image_urls worth fetching before ``write_export`` (docx, html, tex, md and images use crops)."""
    if fmt not in ("docx", "html", "tex", "md", "images"):
        return []
    urls: list[str] = []
    for page in reviewed_result(job).get("pages") or []:
        for element in page.get("elements") or []:
            url = element.get("image_url")
            if (element.get("type") == "Picture" and isinstance(url, str) and url and url not in urls
                    and not is_tiny_picture(element)):
                urls.append(url)
    return urls


def availability(job: dict, *, original_available: bool) -> dict[str, str | None]:
    """Every BATCH_FORMATS key -> None when it can be exported, else a reason code."""
    from .pdf import pdf_reason
    from .text import to_plain_text

    from .fields_export import fields_of

    result = reviewed_result(job)
    tables = collect_tables(result)
    fields = fields_of(job)
    content = has_content(result) or fields is not None
    pictures = any(  # icons are left out of the exports (tidy_for_export)
        e.get("type") == "Picture" and e.get("image_url") and not is_tiny_picture(e)
        for p in result.get("pages") or []
        for e in p.get("elements") or []
    )
    out: dict[str, str | None] = {}
    for fmt in FORMATS:
        if fmt == "xlsx":
            out[fmt] = None if fields is not None or any(t.latex for t in tables) else "no_tables"
        elif fmt == "csv":
            out[fmt] = None if fields is not None or any(t.parsed for t in tables) else "no_tables"
        elif fmt == "txt":
            out[fmt] = None if to_plain_text(result) else "no_text"
        elif fmt in ("docx", "md", "html", "tex"):
            out[fmt] = None if content else "no_text"
        elif fmt == "pdf":
            out[fmt] = pdf_reason(job, result, original_available)
        elif fmt == "images":
            out[fmt] = None if pictures else "no_images"
        else:  # json: the (possibly empty) reviewed result is always exportable
            out[fmt] = None
    return out


def export_filename(job: dict, fmt: str, *, table: int | None = None) -> str:
    _check_format(fmt)
    base = safe_base(document_name(job))
    if fmt == "csv":
        if table is not None:
            return f"{base}-ocr-table-{table}.csv"
        from .fields_export import fields_of, key_information_is_zip

        fields = fields_of(job)
        grids = sum(1 for t in collect_tables(reviewed_result(job)) if t.parsed)
        if fields is not None:
            if grids:  # the key information and the document's tables
                return f"{base}-ocr-key-information-and-tables.zip"
            return f"{base}-ocr-key-information.{'zip' if key_information_is_zip(fields) else 'csv'}"
        if grids > 1:
            return f"{base}-ocr-tables.zip"
    if fmt == "images":
        return f"{base}-ocr-images.zip"
    if fmt == "tex":
        from .latex import has_pictures

        # With pictures the LaTeX export is a ZIP of main.tex and images/.
        return f"{base}-ocr-latex.zip" if has_pictures(reviewed_result(job)) else f"{base}-ocr.tex"
    return f"{base}-ocr.{fmt}"


def write_export(source: ExportSource, fmt: str, out: BinaryIO, *, table: int | None = None) -> ExportInfo:
    """Writes the export to ``out``; raises ExportUnavailable (reason codes as in ``availability``,
    plus "table_not_found" for a csv ``table`` outside 1..table_count; "no_tables" for a csv
    ``table`` that cannot be read as a grid). CPU-bound."""
    _check_format(fmt)
    job = source.job
    reviewed = reviewed_result(job)
    # Repeated headers, footers and logos are written once (unless kept), a two-row table header
    # the OCR read as one is split again, titles and paragraphs the OCR read as table rows move
    # out of the table, and the text is tidied. Not for the PDF, whose text layer sits over the
    # original page.
    numbered = number_figures(reviewed)
    kept = numbered if source.repeats == "keep" else drop_repeated(numbered)
    result = tidy_for_export(split_table_edges(repair_table_headers(kept)))
    name = document_name(job)
    base = safe_base(name)
    crops = source.crops or {}
    language = normalise_language(source.language)
    from .style import normalise_style

    style = normalise_style(source.style)
    from .fields_export import fields_of

    fields = fields_of(job)
    content = has_content(result) or fields is not None
    info = ExportInfo(export_filename(job, fmt, table=table), MEDIA_TYPES.get(fmt, "application/zip"))

    if fmt == "txt":
        from .text import to_plain_text

        text = to_plain_text(result, language)
        if not text:
            raise ExportUnavailable("no_text")
        out.write(text.encode("utf-8"))
    elif fmt == "md":
        from .markdown import write_md

        if not content:
            raise ExportUnavailable("no_text")
        # With picture crops the Markdown comes as a ZIP: the .md plus an images/ folder.
        if write_md(result, out, language, fields, crops=crops, md_name=f"{base}-ocr.md"):
            info = ExportInfo(f"{base}-ocr-md.zip", MEDIA_TYPES["zip"])
    elif fmt == "json":
        from .json_export import write_json

        write_json(job, out, fields)
    elif fmt == "html":
        from .html import write_html

        if not content:
            raise ExportUnavailable("no_text")
        write_html(job, result, crops, out, language, fields, style=style)
    elif fmt == "docx":
        from .docx_export import write_docx

        if not content:
            raise ExportUnavailable("no_text")
        write_docx(job, result, crops, name, out, language, fields, style=style)
    elif fmt in ("csv", "xlsx"):
        tables = collect_tables(result)
        if fmt == "xlsx":
            if fields is None and not any(t.latex for t in tables):
                raise ExportUnavailable("no_tables")
            from .xlsx import write_xlsx

            write_xlsx(job, result, tables, name, out, language, fields, style=style)
        else:
            from .csv_export import key_information_zip_files, table_csv_bytes, write_tables_zip, write_zip

            grids = [t for t in tables if t.parsed]
            if table is not None:
                if not 1 <= table <= len(tables):
                    raise ExportUnavailable("table_not_found")
                if not tables[table - 1].parsed:
                    raise ExportUnavailable("no_tables")  # this table is not a grid
                out.write(table_csv_bytes(tables[table - 1]))
            elif fields is not None:
                # Key information and the document's tables (a ZIP unless it is one CSV alone).
                files = key_information_zip_files(fields, Labels(language), tables, base, result)
                if len(files) == 1:
                    out.write(files[0][1])
                else:
                    write_zip(files, out)
                    info = ExportInfo(info.filename, MEDIA_TYPES["zip"])
            elif not grids:
                raise ExportUnavailable("no_tables")
            elif len(grids) == 1:
                out.write(table_csv_bytes(grids[0]))
            else:
                write_tables_zip(tables, base, out, result)
                info = ExportInfo(info.filename, MEDIA_TYPES["zip"])
    elif fmt == "pdf":
        from .pdf import pdf_reason, write_pdf

        reason = pdf_reason(job, reviewed, source.original_path is not None and Path(source.original_path).is_file())
        if reason:
            raise ExportUnavailable(reason)
        file = job.get("file") if isinstance(job.get("file"), Mapping) else {}
        write_pdf(str(file.get("detected_format") or "").lower(), source.original_path, reviewed, out)
    elif fmt == "tex":
        from .latex import write_tex

        if not content:
            raise ExportUnavailable("no_text")
        if write_tex(job, result, name, out, language, fields, crops):
            info = ExportInfo(info.filename, MEDIA_TYPES["zip"])
    elif fmt == "images":
        from .images import write_images

        write_images(result, crops, out, language, job)
        info = ExportInfo(info.filename, MEDIA_TYPES["zip"])
    return info


def key_information_csv(job: dict, language: str = "en") -> list[tuple[str, bytes]]:
    """The key-information CSV files of a job ("key-information.csv" and, with line items,
    "line-items.csv"), or [] when it has no key information. Used by the batch ZIP."""
    from .csv_export import key_information_files
    from .fields_export import fields_of

    fields = fields_of(job)
    return key_information_files(fields, Labels(normalise_language(language))) if fields is not None else []
