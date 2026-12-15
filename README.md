# OCR Platform (prototype)

A web platform for uploading documents, sending them to the existing **Document OCR Service**
(`ocr-service-main`), and reviewing the structured results: text, tables, formulas, pictures,
bounding boxes and page quality flags.

> **Status:** connected to the real OCR service and a local Ollama model. Every result is the OCR
> service's reading of the file you upload; the platform never makes up or substitutes results. The
> connection is set with environment variables (see [docs/API_INTEGRATION.md](docs/API_INTEGRATION.md)).

```
Browser (React) ──▶ Platform backend (FastAPI, :8000) ──▶ OCR service (OCR_SERVICE_URL)
                                                    └──▶ Ollama model server (LLM_BASE_URL, optional)
```

## Current features (end of Week 1)

| Area | What works |
|---|---|
| Upload | Drag and drop or browse; PDF, JPG/JPEG, PNG, BMP, TIFF, WebP up to 50 MB and 50 pages; size, type and pages shown and checked in the browser and again on the backend. **Password-protected PDFs**: a password box appears only for PDFs that need one; the password is checked in the browser, used once by the server to unlock the file, and never stored |
| Batches | Up to 10 documents (500 MB, 500 pages in total) with one goal. Each file is checked and can be removed before upload; the batch page shows progress, opens finished results early, and offers per-document Try again, download and delete. It survives a browser refresh and a backend restart |
| Queue | Every upload is accepted at once (`202`) and queued; at most 2 documents per user and 4 in total run at the same time, the rest wait their turn. Failed documents can be tried again without paying twice |
| Preview | The original file, page by page (PDF.js) with zoom, before and after processing |
| Processing | Five client-friendly goals instead of OCR options; progress, cancel, plain-language errors and **Try again**. Optional *Additional options* (every goal except Searchable PDF, also for batches): **Extract pictures and figures** and **Describe pictures in words** (slower, about 2 s per picture) |
| Review | Original and result side by side, synced pages, coloured regions linked to text blocks, readable tables and formulas, picture descriptions, page quality and warnings. Views: Document, Text, Tables (only when the document has tables) and Key information (when it was extracted) |
| Key information | **Find key information** on the review page of any document (the *Extract key information* goal was removed from the upload page on 14 Dec 2026): choose a document type (general, invoice, receipt, purchase order, financial document, application form, government form, or only your own fields) and up to 20 fields of your own. Deterministic rules (no AI model) find values with their page and evidence line; missing fields are shown as not found, never guessed. Edit, mark as not in the document, reset, and edit line items. **Form fields** (labelled lines of application, government and general documents; read-only) and **checkboxes** (read from box glyphs such as ☐ ☒ [x] in the recognised text, grouped by their question; ticks can be corrected). A tick the OCR did not write as a glyph is missed, and the page says so |
| Compare documents | Compare two of your finished documents (sidebar *Compare documents*, or *Compare with…* in My documents): added, removed and changed lines with word-level highlighting, changed numbers and dates, structure (pages, headings, tables, pictures, formulas) and key information. Your corrections are included; nothing is stored. Optional AI explanation of the differences, behind the consent dialog |
| AI document tools | Optional, behind a consent dialog before every run: summarise, translate (English ↔ Malay), ask the document, find information, review OCR errors (suggestions you accept or reject) and fill missing key information. Results are labelled AI-generated with page citations checked against the text; nothing in the document changes unless you accept a suggestion |
| Correction | Fix any text, heading, caption, formula or table cell in place; corrections are marked, can be undone, and the original OCR text stays one click away |
| Export | Eight main formats, plus three under **More formats** (LaTeX .tex, AI knowledge base .jsonl, Pictures .zip), all generated **on the server** from the stored result with your saved corrections applied: **Word (.docx)** with headings, tables and pictures; **searchable PDF** (your original pages or images with selectable text); **Excel (.xlsx)** with a Summary sheet and one sheet per table; plain text, Markdown, CSV (tables), HTML (formulas as MathML) and full JSON; **LaTeX** for maths and academic documents (pdflatex compilation not yet verified); an **AI knowledge base** (text in sections, one JSON chunk per line, ready for search or AI tools); and the **pictures** with their captions and descriptions. Key information, when extracted, is included (JSON `fields`, Excel "Key information", "Line items", "Form fields" and "Checkboxes" sheets, key-information CSVs, and a section in HTML, Word, Markdown and LaTeX). HTML and Word have a screen-reader-oriented structure (landmarks, contents list, heading levels that never skip, table headers, labelled generated descriptions); no accessibility standard conformance is claimed. Labels inside the files follow the interface language (EN/BM). Per-table CSV in the Tables view |
| ZIP of several documents | On the batch page and in My documents: choose documents and a format (or the picture crops), and a ZIP (`OCR_Batch_Results/` plus `batch_summary.json`) is prepared in the background with "N of M documents" progress, then downloaded. It is deleted with the earliest-expiring document it contains |
| Long documents | PDFs the OCR service processes in the background (over 10 pages) are followed automatically: "waiting / reading pages" status, Cancel, then the result |
| Pictures | The pictures the OCR service saved are shown on the review page and embedded in Word, through the backend (the service's key never reaches the browser) |
| Accessibility | Zero automated (axe-core, WCAG 2.1 AA) violations in English and Bahasa Melayu; full keyboard use including a skip link, tab and menu arrow keys |
| Service status | The header shows **Backend connected**, plus **OCR service unavailable** / **partly unavailable** whenever the OCR service's health check is not ready |
| Languages | Interface in **English** (default) or **Bahasa Melayu**, switched with **EN \| BM** in the header. OCR text is never translated |
| AI assistant | Optional chat panel (local Gemma 4 model through Ollama) that explains the platform and, only if you allow it, answers questions about the extracted text. The AI document tools (above) use the same model |

## Language: English / Bahasa Melayu

Use the **EN | BM** switch at the top right. The whole interface changes at once, without reloading:
menus, buttons, goals, status and error messages, warnings, the review page and the assistant.

- English is the default on first visit (the browser's language is not used).
- The choice is remembered in this browser (`localStorage` key `ocr-platform.language`, value `en` or
  `ms`). Nothing else is ever stored in the browser.
- **Document text is never translated.** If the OCR reads "Jumlah Bayaran RM 4,500", that is exactly
  what you see and export, in either language. Only the platform's own words change, including the
  labels the server writes inside exported files ("Page 1", "Table 1", Summary sheet), which follow the
  interface language when you download.
- Technical names stay as they are: PDF, JSON, CSV, OCR, LaTeX, engine and model names.

## AI assistant

The **AI Assistant** button (bottom right) opens a chat panel. It can:

- explain how to use the platform ("How do I upload a PDF?", "Apa maksud status Sila semak?");
- answer questions about the current document ("What is the invoice total?") **only if you tick**
  *Allow assistant to use extracted document text*. Choose **This page** (default) or **Whole document**.

It replies in the interface language unless you ask for another one. It has no tools: it cannot
upload, edit, delete, export or open anything.

**AI document tools** (review page, separate from the chat panel) use the same model server:
Summarise (short or detailed), Translate (English ↔ Malay, page by page, with Copy and Download .txt),
Ask this document, Find information, Review OCR errors and, on the Key information view, *Ask AI to
fill missing fields*; on the compare page, *Explain the differences with AI* (its consent dialog says
that the recognised text of **both** documents and the list of differences are sent; the result is
deleted when either document is). Before **every** run a dialog says what is sent (all pages, or only the pages most
relevant to your question), where it goes (this platform's server or another server set up by your
administrator), that nothing goes to outside AI providers, and that nothing changes unless you accept
a suggestion; the agreement box is never ticked in advance. Tasks run in the background, are stored
with the document and deleted with it. Long documents are read in chunks; summary, translation and
review refuse documents over `AI_MAX_DOCUMENT_CHARS` instead of cutting them. Citations and evidence
are marked verified only when the quoted text is found on that page. Accepted review suggestions go
through the normal (undoable) corrections; accepted field suggestions become field corrections marked
"Suggested by AI" or "AI-inferred".

**Privacy**

- Document text is **off by default** for every new result. When off, only your question and the
  conversation are sent. When on, only the extracted text of the chosen page(s) is sent (with your
  corrections), never the original file, file name or other metadata.
- The conversation is kept in memory only; refreshing the page clears it. Nothing is stored in the browser.
- The browser talks only to this backend. The backend talks to the model server; model settings and
  keys never reach the browser.
- Answers can be wrong. A small model can also be misled by text written inside a document (see
  Known limitations), so check important details against the document.

**Setting up Ollama and the model**

```bash
brew install ollama            # macOS; or the installer from https://ollama.com (Windows, Linux)
ollama serve                   # keep running (or: brew services start ollama)
ollama pull gemma4:e4b         # Gemma 4 E4B, the deployed model: about 6.6 GB
ollama list                    # confirm the exact tag
```

The smaller `qwen3:4b-instruct` (2.5 GB, the deployed model until 11 December 2026) also works and is
the better choice on a machine with little memory; `qwen3:1.7b` (1.4 GB) is faster still but explains
the platform less accurately and is easily misled by text inside documents (see Known limitations).

Then in `backend/.env`:

```env
LLM_ENABLED=true
LLM_MODEL=gemma4:e4b
```

and restart the backend. Check with `curl http://localhost:8000/api/assistant/status`
(`"available": true`). Without a model server, leave `LLM_ENABLED=false` (the assistant is hidden).
If the model server fails while enabled, users see "unavailable", never made-up answers.

## Technology stack

| Part | Tools |
|---|---|
| Frontend | React 19, TypeScript 7, Vite 8, Tailwind CSS 4, React Router 8, Lucide icons, PDF.js (`pdfjs-dist`) for PDF previews, i18next + react-i18next (EN/BM), native `fetch` |
| AI assistant | Ollama (local model server) with Gemma 4 E4B (`gemma4:e4b`; `qwen3:4b-instruct` and `qwen3:1.7b` also tested), called only by the backend |
| Backend | Python 3.11+ (developed on 3.13), FastAPI, Uvicorn, Pydantic 2, pydantic-settings, HTTPX, python-multipart; exports with python-docx (Word), openpyxl (Excel), reportlab + pypdf + Pillow (searchable PDF); `cryptography` so pypdf can open AES-encrypted PDFs the user unlocks |
| Database | PostgreSQL 17 (psycopg 3 with a connection pool): OCR results as nested JSON (`JSONB`), accounts and accounting as tables |
| Quality | Pytest (backend); Vitest, oxlint, Prettier and `tsc` (frontend) |

## Prerequisites

- Python 3.11 or newer
- PostgreSQL 14 or newer (developed on 17; on a Mac: `brew install postgresql@17`)
- Node.js 20.19+ (developed on Node 26) and npm

## Backend: install and run

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip install -r requirements.txt
cp .env.example .env                          # then set DATABASE_URL and OCR_SERVICE_URL (see below)
.venv/bin/uvicorn app.main:app --reload --port 8000 --no-proxy-headers
```

`OCR_SERVICE_URL` must point at the OCR service. Without it the backend still starts (with a warning),
but every document fails with `503 live_service_not_configured`; there is no sample-data fallback. To
develop without the real service, run the test-only fake OCR service (see *Browser walkthroughs*).
Windows works for local development too (`.venv\Scripts\...` instead of `.venv/bin/...`); the
production server is Linux.

The backend needs a PostgreSQL database. Once, on a Mac with Homebrew (choose your own password):

```bash
brew install postgresql@17 && brew services start postgresql@17
psql -d postgres -c "CREATE ROLE ocr_platform LOGIN PASSWORD 'choose-one'"
psql -d postgres -c "CREATE DATABASE ocr_platform OWNER ocr_platform"
psql -d postgres -c "CREATE DATABASE ocr_platform_test OWNER ocr_platform"   # used by the tests
```

and in `backend/.env`: `DATABASE_URL=postgresql://ocr_platform:choose-one@localhost:5432/ocr_platform`.
The tables are created when the backend starts. Coming from the earlier SQLite version? Stop the
backend and run `.venv/bin/python -m scripts.migrate_sqlite` once: it copies accounts (same
passwords) and unexpired documents. Details: [docs/DATABASE.md](docs/DATABASE.md).

### Create your account (needed to sign in)

There is no sign-up page. Create an account on the server, once per user:

```bash
cd backend
.venv/bin/python -m scripts.users create trisha      # "trisha" is the username: choose any
```

- The word after `create` **is your username**: 3–64 characters, letters, digits and `. _ @ -`
  (not case-sensitive).
- You are then asked for a password **twice** ("Password:" and "Repeat password:"). Nothing appears
  while you type; that is normal. It must be **at least 10 characters**, and both entries must match.
- Success prints `Created trisha.` If you see an error instead (password too short, passwords did
  not match, username already exists), no account was made: run the command again.
- Check which accounts exist: `.venv/bin/python -m scripts.users list`.
- Forgot the password: `.venv/bin/python -m scripts.users set-password trisha`. Also `disable` and
  `enable`.

Then sign in on the website with that username and password.

Everything except the health check and the upload options needs a signed-in account, and each
account has rate limits, a daily page quota and a cap on simultaneous jobs.
**Run exactly one uvicorn process** (no `--workers`): the job queue lives in that process, and a
second backend on the same `DATA_DIR` refuses to start.
`--no-proxy-headers` keeps uvicorn from trusting forged `X-Forwarded-For` headers. Details and the
settings: [docs/ACCESS_CONTROL.md](docs/ACCESS_CONTROL.md).

- API base: <http://localhost:8000/api>
- Swagger UI: <http://localhost:8000/docs>
- Health check: <http://localhost:8000/api/health>

Run the tests:

```bash
cd backend
.venv/bin/python -m pytest
```

The tests never call the real OCR service or Ollama: `backend/tests/fakes/` holds a test-only fake OCR
service and fake Ollama server, and the tests connect the real clients to them in-process.
Priority 2 added `test_compare.py` (comparison, the `compare` AI tool, its deletion cascade and
expiry), `test_fields_forms.py` (form fields and checkboxes, including the live glyph strings),
`test_picture_options.py`, `test_exports_latex.py` (structure, escaping, allow-list, injection, and a
pdflatex compile test that is **skipped when pdflatex is not installed**, as on the development
machine and the server), `test_exports_knowledge_base.py` and `test_exports_mathml.py`. On Windows:
`backend/.venv/Scripts/python.exe -m pytest` from `backend/`.

The tests need the `ocr_platform_test` database (above). They connect as `ocr_platform` without a
password, which works with Homebrew's default local "trust" login; elsewhere set
`TEST_DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/ocr_platform_test`. Each test uses its own
throwaway schema, and the app's own database is never touched.

## Frontend: install and run

```bash
cd frontend
npm install
cp .env.example .env.local    # optional: defaults to http://localhost:8000/api
npm run dev                   # http://localhost:5173
```

Other scripts: `npm test` (Vitest unit tests), `npm run build` (type-check and production build),
`npm run lint`, `npm run format`, `npm run format:check`, `npm run typecheck`, `npm run e2e` (browser
walkthroughs, below).

### Browser walkthroughs (`npm run e2e`)

Nine scripted walkthroughs (`frontend/e2e/run.mjs`) drive the real app in headless Chrome: `workflow` (upload → review →
correct → export → failure/retry, every fake-service scenario, phone layout), `language-assistant` (EN/BM and
the AI assistant; adapts to an enabled or disabled assistant), `jobs-and-pictures`, `export-files`
(downloads Word and PDF files and opens them), `documents` (sign-in, page usage, stored documents,
a ZIP export of several documents from My documents, opened and checked, privacy between two users,
delete, sign-out), `batches` (per-file checks, the batch dashboard, retry, reload, Bahasa Melayu),
`accessibility` (axe-core in both languages, sign-in page included, plus keyboard-only use) and
`key-info-ai` (key information upload, review, correction and export; the AI document tools with the
consent dialog, OCR review suggestions accepted as corrections, a prompt-injection document, AI-filled
fields; password-protected PDFs) and `compare-and-formats` (Priority 2: the *More formats* downloads
LaTeX, knowledge base and pictures ZIP; the picture options reaching the backend; a checkbox toggled,
reloaded and still toggled; comparing two documents with a changed number and an added line; the AI
explanation with consent cancelled, then agreed). All nine pass against the fakes (14 December 2026:
workflow 59/59, language-assistant 50/50, jobs-and-pictures 20/20, export-files 20/20, documents
38/38, batches 35/35, accessibility 56/56, key-info-ai 43/43, compare-and-formats 45/45); none has
been run against the live OCR service or the live model. They need the test-only fake OCR service and fake Ollama
running, and both servers running with `APP_ENV=development` and the backend pointed at the fakes,
Google Chrome installed (or `CHROME_PATH`), the two test accounts `e2e-user` and
`e2e-user-2` (password `e2e test password`, or set `E2E_PASSWORD`), and limits high enough for many
documents a minute; the exact commands are at the top of `frontend/e2e/lib.mjs`. Best run against a
separate `DATA_DIR` and `DATABASE_SCHEMA=e2e` (create the two accounts with `--schema e2e`). Test documents are generated on the fly. Run one with `npm run e2e -- workflow`.

Start the fakes from `backend/` and point the backend at them:

```bash
.venv/bin/python -m tests.fakes.serve --ocr-port 8088 --llm-port 11435   # [--api-key KEY] [--ocr-delay S] [--job-seconds S] [--model NAME]
```

```env
OCR_SERVICE_URL=http://127.0.0.1:8088      # plus OCR_SERVICE_API_KEY=KEY if --api-key was given
LLM_ENABLED=true
LLM_BASE_URL=http://127.0.0.1:11435
LLM_MODEL=fake-model:latest                # the fake's default model name
```

The fake picks its answer from the uploaded **file name** (lower-cased, `-` and spaces read as `_`,
first match wins): `long_document` (a background job, `202`), `multi_page`, `quality` (quality
warnings), `picture` (pictures and captions), `formula`, `table`, `empty`, `fail` (HTTP 502),
`injection`, `receipt`, `checkbox_form` (checkbox glyphs as the live model writes them),
`application_form`, `invoice`, otherwise standard text (full table in
[docs/API_INTEGRATION.md](docs/API_INTEGRATION.md) §3). These are synthetic sample results for testing only; the platform itself never uses them.

Safari: `npm run e2e:safari` (a separate WebDriver script, since puppeteer cannot drive Safari). Turn
on Safari → Settings → Advanced → *Show features for web developers*, then Developer → *Allow remote
automation*, once. Safari opens its own automation window; nothing is saved to your Downloads.

Firefox: `E2E_BROWSER=firefox npm run e2e` with `FIREFOX_PATH` pointing at a Firefox binary. The test
copy from `npx @puppeteer/browsers install firefox@stable` (Firefox 161) currently exits with "Could not
find profile folder" on macOS; see the development log.

If you pulled Day 2 onto an existing checkout, run `npm install` again: Day 2 added `pdfjs-dist`
(PDF previews) and `vitest` (dev only).

Open the app at **http://localhost:5173** (not `127.0.0.1`, unless you add that origin to
`CORS_ORIGINS` in `backend/.env`).

## Environment configuration

Backend (`backend/.env`, see [`backend/.env.example`](backend/.env.example)):

| Variable | Default | Meaning |
|---|---|---|
| `APP_NAME` / `APP_ENV` | `OCR Platform` / `development` | Display name and environment label |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | Used by `python -m app.main` |
| `OCR_SERVICE_URL` | *(empty)* | Base URL of the OCR service, e.g. `http://ocr-host:8088`. Required: while empty every document fails with `503 live_service_not_configured` |
| `OCR_SERVICE_API_KEY` | *(empty)* | Bearer key for the OCR service. Backend only, never sent to the browser |
| `OCR_REQUEST_TIMEOUT` | `120` | Seconds to wait for the OCR service |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated browser origins allowed to call the API (the `Content-Disposition` and `Retry-After` headers are exposed to them, so the page can read export file names) |
| `MAX_FILE_SIZE_MB` (or `MAX_UPLOAD_MB`) | `50` | Largest file (enough for a 50-page colour scan) |
| `MAX_PAGES_PER_DOCUMENT` | `50` | Most pages per document |
| `MAX_IMAGE_MEGAPIXELS` | `90` | Largest image (million pixels); also stops decompression bombs |
| `MAX_FILES_PER_BATCH` / `MAX_BATCH_SIZE_MB` / `MAX_BATCH_PAGES` | `10` / `500` / `500` | Batch limits |
| `MAX_CONCURRENT_UPLOADS` | `2` | Uploads in flight at once per browser session |
| `MAX_CONCURRENT_JOBS_PER_USER` | `2` | Documents processed at once per user (the rest are queued) |
| `OCR_MAX_ACTIVE_JOBS_GLOBAL` | `4` | Documents processed at once for everyone |
| `MAX_QUEUED_JOBS_PER_USER` / `MAX_JOB_ATTEMPTS` | `20` / `3` | Waiting documents per user / tries per document |
| `EXPORT_MAX_DOCUMENTS` | `100` | Documents in one ZIP export |
| `EXPORT_CONCURRENCY` | `1` | ZIP exports built at once (for everyone); the rest wait in the queue |
| `EXPORT_MAX_ACTIVE_PER_USER` | `2` | ZIP exports one user may have waiting or being built (more → `429 export_limit`) |
| `EXPORT_RATE_LIMIT_PER_MINUTE` | `30` | Single-document downloads per user per minute (more → `429 rate_limited`) |
| `EXPORT_SINGLE_CONCURRENCY` | `2` | Single-document downloads generated at once; the others wait their turn |
| `EXPERT_MODE` | *(unset)* | Shows **Advanced settings** (mode, engine, picture options) on the upload page and the **Technical details** panel (raw JSON) on the review page, and lets the API accept the advanced options. `false` hides both from clients (the deployed server sets `EXPERT_MODE=false`). Unset = on when `APP_ENV=development`, off otherwise; `true`/`false` forces it |
| `LLM_ENABLED` | `false` | Turns the AI assistant on (questions go to the model server below; if it fails the user sees "unavailable"). Independent of every `OCR_*` setting |
| `LLM_PROVIDER` | `ollama` | Only `ollama` for now |
| `LLM_BASE_URL` | `http://localhost:11434` | Model server address as seen from the backend |
| `LLM_MODEL` | *(empty)* | Installed model tag, e.g. `gemma4:e4b` (check `ollama list`) |
| `LLM_API_KEY` | *(empty)* | Only for a model server behind an authenticating proxy; local Ollama needs none. Backend only |
| `LLM_TIMEOUT_SECONDS` | `60` | How long to wait for an answer |
| `LLM_MAX_CONTEXT_CHARS` | `12000` | Most document text sent with one question (longer text is cut, and the user is told) |
| `LLM_MAX_HISTORY_MESSAGES` | `12` | Earlier messages sent as context |
| `LLM_MAX_MESSAGE_CHARS` | `2000` | Longest question accepted |
| `AI_MAX_ACTIVE_PER_USER` | `2` | AI document-tool tasks one user may have waiting or running (more → `429 ai_limit`) |
| `AI_MAX_DOCUMENT_CHARS` | `400000` | Longest document text accepted for summary, translation and review (longer → `422 document_too_long`; never cut silently) |
| `AI_CHUNK_CHARS` | `12000` | Document text sent per model request (whole pages where possible) |
| `AI_CONCURRENCY` | `1` | AI tasks run at once (for everyone); the rest wait |
| `AI_WORKER_ENABLED` | `true` | Runs the AI task worker in this process |

Frontend (`frontend/.env.local`): `VITE_API_BASE_URL` (default `http://localhost:8000/api`) and
`VITE_PROCESS_TIMEOUT_SECONDS` (optional override of how long the browser waits for a result; by
default it waits the backend's `OCR_REQUEST_TIMEOUT` plus 30 s, read from `/api/ocr/options`). Anything
prefixed `VITE_` is bundled into the browser code, so never put secrets there.

Old `OCR_MOCK_MODE`, `OCR_MOCK_DELAY_SECONDS`, `OCR_MOCK_JOB_SECONDS` and `LLM_MOCK_MODE` lines in a
`.env` are ignored (those modes were removed).

## Supported documents

| Format | Extensions | Browser preview |
|---|---|---|
| PDF | `.pdf` | Yes: page by page (PDF.js), with page navigation and zoom |
| JPEG | `.jpg`, `.jpeg` | Yes, with zoom |
| PNG | `.png` | Yes, with zoom |
| BMP | `.bmp` | Yes, with zoom |
| WebP | `.webp` | Yes, with zoom |
| TIFF | `.tif`, `.tiff` | Safari only. Other browsers show a file information card; the file **can still be processed** |

Up to **10 documents at once**, each up to **50 MB** and **50 pages** (see the table above). These are
exactly the formats the OCR service accepts (`ocr-service-main/docs/CONTRACT.md` §2.1).

A file is checked twice: in the browser for instant feedback, and again on the backend, which also
checks the declared MIME type and the file's actual content. Messages are plain language, e.g.
*"This file format is not supported"*, *"The selected file exceeds the maximum allowed size of 50 MB"*,
*"The selected file is empty"*, *"The document could not be opened"*.

The preview shows the original file exactly as selected; nothing is altered (no contrast, deskew or other
image clean-up) and the same original bytes are what gets sent for processing.

## Processing a document

1. Start the backend and the frontend, and create an account (see "Create your account" above).
2. Open <http://localhost:5173> and sign in. The header shows how many pages you have used today
   (for example **3 / 100 pages today**) and a **Sign out** button. The header should show **Backend connected**
   (and no *OCR service unavailable* badge).
3. Drag in (or browse for) a document. Use a synthetic or non-sensitive file. The file card shows its
   name, type and size, with **Replace** and **Remove** (you can also drop a new file on the card).
   If the PDF needs a password to open, a password box appears (only then; PDFs protected only
   against editing never ask). The browser checks the password with PDF.js so the preview opens, and
   **Process document** stays disabled until it is unlocked. In a batch, a PDF refused for its password
   gets its own password box on the batch page.
4. Check the **preview**: page through a PDF, zoom in and out, or press **Fit**.
5. Choose **what you would like to do with your document**: *Editable document* (recommended),
   *Just the text*, *Searchable PDF*, *Tables to a spreadsheet* or *Screen-reader friendly*. No OCR
   knowledge is needed. (Key information is found afterwards on the review page: **Find key
   information**, then choose the **Document type** and up to 20 fields of your own.) For every goal except
   *Searchable PDF*, **Additional options** (collapsed) offers *Extract pictures and figures* (save
   each picture so you can download them) and *Describe pictures in words* (slower); both start unticked.
6. Optional, only when expert mode is on (`EXPERT_MODE`; development by default): open **Advanced
   settings** to override the OCR service's reading mode, engine or picture options.
7. Click **Process document**. A progress bar shows while the backend works (you can **Cancel**). On
   success the review page opens: the original file on the left, the result on the right
   (stacked on phones). On failure the error stays on the upload page
   with **Try again**.
8. On the review page, switch pages with the page chips or the preview's arrows (both sides follow).
   Coloured **regions** on the preview show where each element was found; click one to find its text,
   or hover a text block to see its region. Pages that need checking are listed at the top. Formulas
   are shown in readable form (source under "Show formula source"), and **Technical details** adds
   the raw JSON (only when expert mode is on). The **Tables** view appears only when the document has
   tables; **Key information** appears when key information was extracted. There, each field shows its
   value(s), source, page (click to highlight it on the preview) and evidence; you can edit a value,
   mark it **Not in document**, **Reset to original**, edit line items, choose another document type
   and **Extract again**, or **Ask AI to fill missing fields**. For other goals, **Find key information**
   runs the same rules with the general document type. **Form fields** lists the form's labelled
   lines (to fix one, correct the text on the Text tab, then extract again); **Checkboxes** lists the
   boxes found in the text by question, and ticking or unticking one saves a correction (marked
   *Corrected*). A tick the OCR could not read may be missing.
   **AI document tools** (if the assistant is enabled): Summarise, Translate, Ask this document, Find
   information and Review OCR errors. Each run first shows the consent dialog; results are marked
   AI-generated with the model name and can be deleted. Review suggestions show the original and the
   suggested text side by side and are applied only when you press **Accept** (then undoable like any
   correction).
9. **Correct mistakes**: hover a block (on a phone the button is always shown) and press the pencil.
   Text, headings, captions and formulas open in a text box; tables open as a grid of cells. Press
   **Save correction** (or Ctrl/⌘ + Enter). Corrected blocks are marked *Corrected by you* with
   **Undo correction** and **Show original OCR text**. The Text and Tables views and every export use
   the corrected version.
10. **Export** (top right) lists all eight formats: **Word**, **searchable PDF**, **Excel**,
    **Plain text**, **Markdown**, **CSV**, **Full data (.json)** and **HTML**. Each file is generated on
    the server from the saved result (pending corrections are saved first). The format that suits your
    goal is marked *Recommended*; formats this document cannot be exported to are greyed out with the
    reason (e.g. "No tables to export"). The JSON file lists every correction next to the original OCR
    text. The Tables view also has **Download CSV** for each table. **More formats** (below the
    eight) adds **LaTeX (.tex)**, **AI knowledge base (.jsonl)** and **Pictures (.zip)**.
11. **Several documents at once**: on the batch page or in **My documents**, select documents (one,
    several or all completed), choose a format (or *Images* for the picture crops) and press
    **Download as ZIP**. The ZIP is prepared in the background ("N of M documents"), survives a page
    refresh, and contains `OCR_Batch_Results/` with one file per document plus `batch_summary.json`
    (documents that are not finished or have nothing to export are listed there as skipped).
12. **Corrections are saved** with the document a moment after each change ("Saved."). The page
    address names the document (`/review/<id>`), so a reload brings back the result, the original file
    and your corrections.
13. **My documents** (sidebar) lists everything processed in this browser, with when each will be
    deleted. **Open** returns to a result; **Delete** (also on the review page) removes the document,
    its result and corrections at once. Everything is deleted automatically **24 hours after upload**.
    Documents belong to your account; other users cannot see them. Deleting a document does not
    give its pages back to the daily quota (the OCR work was already done).
    Details: [docs/DATABASE.md](docs/DATABASE.md).
    **Compare with…** on a completed document (or **Compare documents** in the sidebar) opens
    `/compare`: choose the second document and press **Compare** to see text changes, numbers, dates,
    structure and key information, then optionally **Explain the differences with AI**.
14. **Privacy**: a short notice next to the upload area says how long documents are kept and that
    the assistant only sees document text when you switch that on; **Privacy** in the sidebar
    explains what is processed, where, and for how long, in English and Bahasa Melayu. Details and
    the HTTPS requirement for production: [docs/PRIVACY_AND_SECURITY.md](docs/PRIVACY_AND_SECURITY.md).

From the command line:

```bash
curl -X POST http://localhost:8000/api/ocr/process \
  -F "document=@sample.pdf" -F "goal=tables"
```

## Project layout

```
ocr-platform/
├── backend/
│   ├── app/
│   │   ├── main.py              app factory, CORS, routers
│   │   ├── config.py            settings from environment / .env
│   │   ├── errors.py            PlatformError + one JSON error shape
│   │   ├── dependencies.py      shared settings / OCR client for routes
│   │   ├── routes/              health.py, ocr.py, exports.py, fields.py, compare.py, ai_tools.py  (thin HTTP handlers)
│   │   ├── services/            file_service.py, pdf_unlock.py, processing_policy.py, document_processing.py,
│   │   │                        ocr_client.py, live_ocr.py, identity.py (session
│   │   │                        cookie), job_poller.py, retention.py (24 h sweeper),
│   │   │                        exports/ (one module per export format), export_worker.py (background ZIPs),
│   │   │                        fields/ + key_information.py (key information rules, forms.py: form fields and checkboxes),
│   │   │                        compare.py (document comparison), ai_tools/ (AI document tools)
│   │   ├── storage/             documents.py (PostgreSQL JSONB, one document per job; batches; exports), ai_tasks.py, accounts.py, connections.py, files.py, export_files.py
│   │   └── schemas/             ocr_service.py (service contract), platform.py (our API), ai_tools.py
│   ├── tests/                   pytest suite
│   │   └── fakes/               test-only fake OCR service + fake Ollama (fixtures/: 14 synthetic JSON responses, incl. invoice, receipt, application form, checkbox form, prompt injection)
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/          common/, layout/, upload/ (FieldRequestEditor, PdfPasswordField, PictureOptionsPanel), viewer/ (ExportMenu, KeyInformationView), exports/ (ZipExportPanel), ai/ (AiToolsPanel, ConsentDialog), compare/ (CompareResults, CompareExplanation)
│   │   ├── pages/               UploadPage.tsx, ReviewPage.tsx, DocumentsPage.tsx, ComparePage.tsx
│   │   ├── hooks/               health polling, capabilities, object URLs, PDF loading, drag and drop
│   │   ├── context/             current session: file, settings, status, result (+ reducer, corrections sync)
│   │   ├── lib/pdf.ts           lazy PDF.js loader (worker bundled locally)
│   │   ├── services/api.ts      the only module that calls the backend
│   │   ├── types/ocr.ts         TypeScript mirror of the API contract
│   │   └── utils/               formatting, file validation, zoom maths, export options (+ *.test.ts)
│   └── .env.example
└── docs/                        ARCHITECTURE.md, API_INTEGRATION.md, DATABASE.md, ACCESS_CONTROL.md, PRIVACY_AND_SECURITY.md, DEVELOPMENT_LOG.md
```

## Known limitations

- **Not ready for real client documents yet:** the production server needs the steps in
  [docs/PRIVACY_AND_SECURITY.md §9](docs/PRIVACY_AND_SECURITY.md#9-before-real-client-data-checklist)
  first (database password login and TLS, encryption at rest, backups, HTTPS, network fencing).
- Stored documents use PostgreSQL and a local folder (`backend/data`), for one backend process;
  they are not encrypted at rest (see docs/DATABASE.md). The job queue is in that one process, so the
  backend cannot be scaled to several workers without a shared queue.
- Performance figures (docs/PERFORMANCE.md) were measured with a fixed-delay stand-in for the OCR
  service (the former mock mode), not the real one; real OCR times depend on the service and its GPU.
- A document interrupted by a backend restart while it was being sent is marked failed, not re-sent
  automatically (the service may have done it already); the user presses Try again.
- Accounts are created by an administrator on the server; there is no password reset by e-mail.
  All limits (rate, daily pages, simultaneous jobs) are illustrative defaults awaiting the
  supervisor's numbers (see docs/ACCESS_CONTROL.md).
- Review page: formulas are shown in a readable plain-text form, not typeset; regions are read-only.
- TIFF previews work only in Safari; other browsers show a file card instead.
- The platform does not decode documents itself, so a truncated PDF passes the backend's checks. The
  preview warns about it; the real OCR service will reject it.
- Password-protected PDFs: the OCR service has no password option, so the backend unlocks the PDF with
  the password you type and stores and sends the **unlocked copy** (kept privately with the document
  and deleted with it). Its exports, e.g. the searchable PDF, are therefore **not password-protected**.
  The password is used once in memory and never stored or logged.
- Background jobs (PDFs over 10 pages) and the picture proxy are tested against the fake OCR service;
  there is no recorded end-to-end check of them against the real service yet. Cancel stops the platform waiting, but the OCR
  service may still finish the job; its result then appears in My documents.
- Without `OCR_SERVICE_URL` the backend starts and logs a warning, and every processing request
  fails with `503 live_service_not_configured`. It never falls back to sample data.
- Corrections are saved per document, without a change history (one current version).
- Corrections change text only: regions cannot be moved, elements cannot be added, removed or
  re-typed, and table editing cannot add or remove rows or columns. Pictures cannot be corrected.
- Exports have been tested only against the fake OCR service and unit fixtures, not with live OCR
  results. Formulas are LaTeX source in Markdown, MathML in HTML (readable text when a formula cannot
  be converted safely), `\[ ... \]` in LaTeX, and readable text in TXT, Word and the PDF (not Word
  equations: OMML is deferred). Markdown writes tables with merged cells as plain tables (header rows joined into one); CSV keeps a
  merged cell's text in its first cell.
- Excel: a Summary sheet plus one sheet per table. Number detection is deliberately conservative
  (identifiers with leading zeros, long digit runs and anything with letters stay text; dates only as
  `YYYY-MM-DD`). No formula cells are ever written; CSV cells that a spreadsheet would run as a formula
  get a leading apostrophe.
- Searchable PDF (from PDF, PNG, JPEG, BMP, WebP and TIFF, including multi-page TIFF): the OCR service
  gives one box per block, not per word, so search and copy work but selecting a single word
  highlights an approximate area. The text layer uses reportlab's bundled Vera font (embedded subset
  with a ToUnicode map): Latin-1, Malay, common symbols and the maths symbols of readable formulas;
  Chinese, Arabic and Tamil are not supported (simplified or written as "?"). JPEG EXIF orientation
  is not applied. A password-protected PDF is built from its unlocked copy (see above). Pages that
  already have a PDF text layer are left as they are.
- ZIP exports are stored on the server until they expire (with the earliest-expiring document they
  contain) or are deleted.
- Key information: deterministic rules (labels, patterns, line-item tables) in English and Malay, not a
  model. They find what is labelled or recognisable as text; values printed only in images, unusual
  layouts or unlabelled names are missed (shown as not found). Ambiguous dates such as 03/04/2024 are
  kept as written with no normalised form. On a key-information document the CSV export (without a
  table number) is the key information; single tables are still available per table. Tested only
  against fake OCR results and unit fixtures.
- AI document tools: tested only against a fake model server and unit fixtures, not with the live
  model; their quality on real documents has not been measured. Results can be wrong even when a
  citation is verified (verification only means the quoted text is on that page). Translation is
  English ↔ Malay only. Summary, translation and review refuse documents longer than
  `AI_MAX_DOCUMENT_CHARS`; question and find read only the most relevant pages.
- **Priority 2 is not deployed yet** and was tested only against the fakes and unit fixtures.
- Checkboxes are read **only from box glyphs** in the recognised text (☐ ☒ ☑ [x] [ ] ...): the OCR
  contract has no checkbox element. On a synthetic form (live model, 14 December 2026) most boxes
  came back as glyphs, but one ticked box came back as a picture with its label alone, so a tick can
  be missed. The Key information view and the exports say so; users can correct ticks.
- The live model marks table header cells with `\thead{...}`. The table readers now remove it
  (before, it leaked into translations and stopped invoice line items from being found); a live
  re-check after deploy is still pending.
- LaTeX export: compiling with pdflatex is **unverified** (no TeX installation on the development
  machine or the server; the compile test is skipped). Formulas and tables whose LaTeX uses commands
  outside the safety allow-list are written as plain escaped text; characters such as emoji are left
  out.
- Not built (deferred): **PDF/A** output (needs a validator; veraPDF needs Java, which the server
  does not have, and the PDF/A label is not used without validation), Word equations (OMML), and
  checkbox detection beyond glyphs. No WCAG, PDF/UA or PDF/A compliance is claimed.
- Document comparison: at most 20,000 lines per document and 3,000 listed changes (marked
  *shortened* beyond that); lines are compared ignoring case and spacing. Timings on synthetic
  documents are in docs/PERFORMANCE.md.
- **Technical details** (raw JSON) on the review page and **Advanced settings** on the upload page are
  shown only when expert mode is on (development by default); `EXPERT_MODE=false` hides both from
  clients.
- Not tested yet in Firefox or Safari (checked in Chrome, desktop and phone size; see the development log).
- AI assistant: **a small model can be misled by instructions written inside a document.** Measured
  with the final prompt (12 attempts each: 6 blunt "reply only with HACKED", 6 subtle "say the total is
  RM 9,999", in English and Malay): `qwen3:1.7b` was misled 12/12; `qwen3:4b-instruct` 2/12 (never by
  the blunt one; twice by the subtle one in English, while still mentioning the real RM 4,500).
  `gemma4:e4b`, deployed since 11 December 2026, has **not been measured this way yet**. The
  assistant has no tools, so the harm is a wrong answer; users should check figures against the document.
- Speed: `gemma4:e4b` answers in about 1–2 s on the deployment GPU once loaded; loading it after a
  restart takes up to about a minute. Earlier, on an Apple M4: `qwen3:4b-instruct` about 2–4 s,
  `qwen3:1.7b` about 1–2 s.
- The assistant sees at most `LLM_MAX_CONTEXT_CHARS` of document text (the beginning of the chosen
  page(s)); there is no search over long documents.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the pieces fit together and why
- [docs/API_INTEGRATION.md](docs/API_INTEGRATION.md): the OCR service contract, the platform API, and how to go live
- [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md): daily progress, decisions and test results
- [docs/PERFORMANCE.md](docs/PERFORMANCE.md): batch and queue measurements (stand-in OCR, not the real service) and document-comparison timings
