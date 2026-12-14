# Export Test Report

**Scope:** export quality assurance, formatting and optimisation (spec sections 1–30).
**Date:** 14 December 2026.
**Branch:** `remove-mock-mode`. The export work described here is **not yet committed**.

All test documents are **synthetic** (`backend/tests/exports/fixtures.py`, T01–T24). No real or
client document was used. No OCR or AI service was called. Every number below was **measured**
on the machine described in §5; nothing is estimated unless it says so.

**Status words:**

| Status | Meaning |
|---|---|
| **PASS** | Tested, and the test succeeded |
| **FAIL** | Tested, and it failed |
| **PARTIAL** | Some aspects tested and passing, others not tested |
| **NOT VERIFIED** | No test possible here; the reason is given |
| **NOT APPLICABLE** | The check does not apply to that format |

## 1. Summary

**Formats:**
- Ten formats are offered: Word, Searchable PDF, Excel, plain text, Markdown, CSV, JSON, HTML,
  LaTeX and Pictures (ZIP). The AI knowledge base (JSONL) export was **removed** on the
  product owner's instruction during this work.

**Shared design:**
- One shared design system (`backend/app/services/exports/style.py`): palette, fonts, sizes,
  A4 page and three style presets.
- Every writer was reworked against the spec.

**Tests:**
- Backend: **1,668 passed, 1 skipped**. The skipped test needs a LaTeX compiler.
- Of these, **588** are new export QA tests in `backend/tests/exports/`.
- Frontend: 291 unit tests pass.
- Browser walkthroughs: all 9 suites, **369 of 369** checks pass.

**Visual check:**
- Word and Excel samples were opened in **Microsoft Word and Excel** (Office 16, this PC) and
  printed to PDF, and the pages were looked at.
- HTML and Markdown were screenshotted in Chrome at desktop and phone widths.
- **LaTeX was not compiled**: there is no TeX installation here.

**Visual checking found three bugs that structural tests had missed. All are fixed and now
tested:**
1. Excel: the Contents and Key information sheets had no print setup, so their columns split
   across pages. An invoice workbook printed as 8 pages for 4 sheets; it now prints as 4.
2. HTML on a phone: wide tables were squeezed to one letter per line instead of scrolling.
3. HTML: numbers in the Key information and Line items tables were left-aligned.

## 2. Audit: what was wrong before

| Format | Problems found |
|---|---|
| Word | Generic "Table Grid" tables, default fonts, no header colour, a page break after every OCR page, formulas as plain text, no landscape for wide tables, pictures capped at 6" |
| Searchable PDF | Invisible text used a Latin-only font, so Chinese and Tamil became "????" and could not be searched; the merge step rewrote the original page drawing data; pages that already had text got a duplicate layer |
| Excel | One "Summary" sheet design; little styling; no print setup; numbers in brackets stayed text |
| CSV | Documents with key information **lost their tables** (found by the new cross-format test) |
| Plain text | Mostly sound; no page separators; lists not grouped |
| Markdown | **OCR text not escaped**: `<script>`/`<img onerror>` came through as live HTML; merged tables were a LaTeX code block |
| HTML | Generic grey style, ignored the style presets, two `h1`s, no print stylesheet, warnings and low confidence not shown |
| LaTeX | Allow-list sound; tables passed through raw; no long-table or landscape handling; pictures not included |
| Pictures | Flat names; no manifest; captions not linked to pictures |
| JSON | No schema; original and corrected text not kept apart; private keys could leak if added later |

## 3. Improvements made

- **Design system:**
  - Calibri 11 pt body, sized headings, navy/teal palette, A4 with 0.75" margins.
  - Presets **Professional** (navy headers, banded rows), **Minimal** (black and white, for
    printing) and **Original** (plain).
  - The style is chosen in the Export menu (stored per browser) and applies to Word, Excel and
    HTML, single and batch.
- **Word:**
  - Real styles and a "Page X of Y" footer.
  - Text flows instead of breaking at each OCR page; repeated page headers and footers are kept
    once.
  - Tables: header rows repeat, numbers right-aligned, identifiers kept as text, bold total rows,
    merged cells kept, rows never split.
  - Tables of 7 or more columns go on a landscape page.
  - Pictures keep their aspect ratio and are down-sampled to about 220 dpi, with the caption
    under each picture.
  - **Formulas are editable Word equations**, with the LaTeX source below each; unsupported
    commands fall back to readable text.
- **Searchable PDF:**
  - A Unicode invisible font, so every script is searchable and copyable.
  - The original page content is byte-identical (the text layer is an added stream).
  - No duplicate layer on pages that already have text.
  - Rotation and CropBox are handled.
- **Excel:**
  - One sheet per table, named from its caption, and a Contents sheet with links.
  - Styled header, banding and total rows; frozen panes; AutoFilter.
  - Accounting negatives (`(742,118.25)` → -742118.25) and ISO dates.
  - Identifiers of 10 or more digits and leading zeros stay text.
  - A table split over pages is joined back into one sheet.
  - Every sheet prints on A4, one page wide, landscape when wide, with the header row repeated.
- **CSV:**
  - Tables are included with key information (`…-key-information-and-tables.zip`).
  - Titles in file names.
  - Formula-injection guard kept.
- **Plain text:** page separators ("--- Page 2 of 4 ---"), grouped lists, tidy whitespace.
- **Markdown:**
  - All OCR text is escaped.
  - Merged tables become HTML tables.
  - Formulas use `$…$`/`$$…$$`; formulas outside the LaTeX allow-list become a code block
    (shown, never rendered).
  - With pictures, a ZIP containing `images/`.
- **HTML:**
  - Themed with the presets; one `h1`; heading levels never skip.
  - Numbers right-aligned; a print stylesheet.
  - Processing notes and low-confidence badges.
  - Strict CSP: `default-src 'none'`, no scripts, no network.
- **LaTeX:**
  - booktabs tables rebuilt from parsed cells, with `\multicolumn`/`\multirow`.
  - `longtable` over 40 rows; landscape for wide tables.
  - With pictures, a ZIP of `main.tex` plus `images/`.
- **Pictures ZIP:** `Extracted_Images/page_001_figure_001.png`, original bytes, plus a
  `manifest.json` (page, size, sha256, caption, description) and `descriptions.txt`.
- **JSON:**
  - `schema_version` 3.0 with a JSON Schema.
  - Original, corrected and final text kept apart.
  - Parsed table grids; private keys removed at every level; no NaN.
  - The `document` and `result.pages` fields of the old layout are kept, so existing consumers
    keep working.
- **Export menu:** counts ("3 tables, one sheet each"), reasons when a format is unavailable,
  and the style choice. It can be used fully by keyboard (tested).
- **Batch ZIP:** LaTeX and Markdown bundles are unpacked into their own folder, keeping
  `images/` paths working.

## 4. Test matrix

Columns:
- **Content:** the text, tables and values match the source (T01–T24, cross-format tests).
- **Format:** the file is read back by a real parser (python-docx, openpyxl, pypdf/pdfium, csv,
  json and jsonschema, an HTML parser, markdown-it, a LaTeX structure validator).
- **Security:** T24 injection document.
- **Visual:** looked at as rendered output.

| Format | Content | Format | Security | Visual | Presets | Batch ZIP |
|---|---|---|---|---|---|---|
| Word | PASS | PASS (also valid against the ISO 29500 schemas) | PASS | **PASS**: opened in Word 16, all 17 samples | PASS: looked at in Word | PASS |
| Searchable PDF | PASS (pdfium search hits inside the OCR boxes) | PASS | NOT APPLICABLE | PARTIAL: rendered with pdfium; not opened in Acrobat | NOT APPLICABLE | NOT VERIFIED (needs a stored original; covered by API tests) |
| Excel | PASS | PASS | PASS (formula guard) | **PASS**: opened in Excel 16, all 11 samples; see §7 for paper size | PASS: looked at in Excel | PASS |
| Plain text | PASS | PASS | PASS | NOT APPLICABLE | NOT APPLICABLE | PASS |
| Markdown | PASS | PASS | PASS | PASS: rendered with markdown-it, screenshotted in Chrome | NOT APPLICABLE | PASS |
| CSV | PASS | PASS | PASS | NOT APPLICABLE | NOT APPLICABLE | PASS |
| JSON | PASS | PASS (schema) | PASS | NOT APPLICABLE | NOT APPLICABLE | PASS |
| HTML | PASS | PASS | PASS (0 network requests) | **PASS**: Chrome at desktop and phone widths | PASS | PASS |
| LaTeX | PASS | PARTIAL: structure validated | PASS | **NOT VERIFIED**: no TeX compiler | NOT APPLICABLE | PASS |
| Pictures | PASS | PASS | PASS (safe names) | NOT APPLICABLE (original bytes, checked by sha256) | NOT APPLICABLE | PASS |

**New export test files** (pytest counts after parametrisation):

| File | Tests |
|---|---|
| test_cross_format.py | 143 |
| test_docx_export.py | 88 |
| test_markdown_export.py | 74 |
| test_txt_export.py | 45 |
| test_json_export.py | 36 |
| test_latex_export.py | 36 |
| test_html_export.py | 37 |
| test_pictures_export.py | 31 |
| test_xlsx_export.py | 25 |
| test_pdf_export.py | 24 |
| test_csv_export.py | 24 |
| test_export_security.py | 21 |
| test_batch_bundles.py | 4 |
| **Total** | **588** |

## 5. Measured performance

**How it was measured:**
- **Machine:** Windows 11, Intel 12-thread CPU, Python 3.13.
- **Source:** `qa/exports/benchmark_results.json`, written by `qa/exports/run_export_qa.py`.
- **Timing:** median of 5 runs.
- **Memory:** peak Python allocation (tracemalloc), not whole-process memory.
- **Searchable PDF:** uses synthetic stand-in scans (150-dpi A4 image pages), not real scans.

| Document | Word | PDF | Excel | TXT | MD | CSV | JSON | HTML | LaTeX | Pictures |
|---|---|---|---|---|---|---|---|---|---|---|
| T01 letter, 1 page | 25 ms / 37 KiB | 2 ms / 74 KiB | n/a | 0.1 ms | 0.1 ms | n/a | 0.2 ms | 0.1 ms | 0.2 ms | n/a |
| T04 300-row table, 3 pages | 210 ms / 45 KiB | 42 ms / 226 KiB | 59 ms / 16 KiB | 12 ms | 13 ms | 12 ms | 12 ms | 13 ms | 15 ms | n/a |
| T22 50 pages, 10 tables | 77 ms / 38 KiB | 84 ms / 3.5 MiB | 41 ms / 12 KiB | 3 ms | 6 ms | 2 ms | 9 ms / 312 KiB | 4 ms / 86 KiB | 13 ms | n/a |
| T23 8 pictures (two 2400×1600) | 174 ms / 119 KiB | 3 ms | n/a | 0.1 ms | 17 ms / 79 KiB | n/a | 0.4 ms | 0.6 ms / 113 KiB | 0.8 ms | 0.7 ms / 80 KiB |

**Notes on these numbers:**
- **Searchable PDF size:** the text layer adds 1–5% to the scan. T22: 3,587 KiB scan →
  3,620 KiB searchable PDF.
- **Memory:** the largest peak Python allocation was **15 MB**, for the T22 searchable PDF.
  Word peaks at about 2.4 MB.
- **Batch ZIP:** 20 mixed documents through the real batch worker, with a stand-in database:

  | Format | Time | ZIP size |
  |---|---|---|
  | Word | 1.95 s | 880 KiB |
  | HTML | 0.91 s | 168 KiB |
  | Excel | 0.58 s | 81 KiB |
  | Markdown | 0.35 s | 113 KiB |
  | CSV | 0.28 s | 17 KiB |
  | Pictures | 0.15 s | 98 KiB |

- No limits were raised. The single API worker and the existing export concurrency are
  unchanged; no new infrastructure was added.

## 6. Verification performed

**Automated tests:**
- Backend full suite: **1,668 passed, 1 skipped** (`pdflatex` not installed).
- Frontend: TypeScript clean, **291** unit tests pass, oxlint clean.
- Browser walkthroughs (Chrome, every suite): **369 of 369** checks pass.

**Visual check of Word and Excel:**
- `render_office.ps1` opened each sample read-only in Word and Excel and exported it to PDF.
- `render_pages.py` turned the PDFs into page images, which were looked at.
- **Confirmed:**
  - A4 Word pages, footer, heading styles.
  - Real equations.
  - Merged two-row headers, bold total row with a rule.
  - Right-aligned numbers with brackets.
  - Leading zeros and a 16-digit account code kept.
  - Pictures with captions underneath.
  - One Excel page per sheet after the fix.

**Visual check of HTML and Markdown:**
- `screenshot_html.mjs` screenshotted each sample in Chrome at 1100 px and 390 px.
- No HTML page scrolls sideways.
- 0 network requests.

**Security:** the T24 document (script tags, `javascript:` links, `\input`/`\write18`,
spreadsheet formulas, path-traversal file name) was checked in every format. Everything shows
as text, and nothing executes or escapes.

## 7. Limitations (not claimed)

- **LaTeX is not compiled here:**
  - Only its structure is validated: braces, environments, packages, allowed commands, and that
    every included image is present.
  - LaTeX drops scripts other than Latin (Chinese, Tamil, emoji), and the file says so in a
    comment.
- **Excel paper size:** this PC's Excel prints *every* workbook on US Letter, even one it made
  itself and set to A4, so the Excel preview pages are Letter. Excel reads our files' paper size
  as A4 (checked through Excel itself), but an A4 print of the Excel samples was not seen.
- **No visual check on the server:** it has no Office, LibreOffice or TeX.
- **Not tested in other viewers:** the searchable PDF was checked with pypdf and pdfium only,
  not Acrobat or pdf.js. Word was checked in Word 16 only, not LibreOffice or Google Docs.
- **Searchable PDF text selection:** the OCR gives line boxes, not word boxes, so selecting one
  word highlights an approximate spot within its line.
- **No accessibility compliance claimed:** the HTML has headings, captions, `th scope`, alt
  text and keyboard-usable menus, but WCAG or PDF/UA compliance was **not** independently
  validated.
- **Not verified against the live OCR service:** these are synthetic results shaped like the
  service's output; this report does not claim live OCR compatibility.
- **Export preview (§17):** not built. The Export menu shows what each format will contain
  (counts) and why a format is unavailable.

## 8. Files

**Evidence and scripts (`qa/exports/`):**

| File | Contents |
|---|---|
| `samples/` | Every format for 11 test documents |
| `samples/presets/` | Word, Excel and HTML in each style |
| `screenshots/pages/` | Office and PDF page images |
| `screenshots/html/` | Chrome screenshots |
| `benchmark_results.json` | Measured timings |
| `run_export_qa.py`, `render_office.ps1`, `render_pages.py`, `render_markdown.py`, `screenshot_html.mjs`, `package_samples.py` | How all of the above was produced |

**Code:**
- **Backend exports:** `backend/app/services/exports/` (every writer, plus `style.py` and
  `json_schema.json`).
- **Backend export plumbing:** `services/export_worker.py`, `routes/exports.py`,
  `schemas/platform.py` (`style`).
- **Frontend:** `components/viewer/ExportMenu.tsx`, `utils/exportCounts.ts`,
  `utils/exportStyle.ts`, `services/api.ts`.
