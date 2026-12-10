# Architecture

## 1. The big picture

```
┌──────────────┐   HTTP/JSON    ┌──────────────────────────────┐   HTTP (later)   ┌──────────────────┐
│ React app    │ ─────────────▶ │ Platform backend (FastAPI)   │ ───────────────▶ │ OCR service      │
│ (browser)    │  /api/...      │                              │  POST /ocr       │ (ocr-service-main│
│              │ ◀───────────── │  routes → services → client  │ ◀─────────────── │  on the GPU host)│
└──────────────┘                └──────────────┬───────────────┘                  └──────────────────┘
                                               │ (now)        │ HTTP  /api/chat, /api/tags
                                               ▼              ▼
                                     mocks/fixtures/*.json   ┌────────────────────────────┐
                                                             │ LLM adapter → Ollama → Qwen│
                                                             │ (or canned mock replies)   │
                                                             └────────────────────────────┘
```

There are three separate programs:

1. **Frontend** (React, runs in the browser). Shows the upload form and the results. It only ever
   talks to *our* backend.
2. **Platform backend** (FastAPI, this repo). Validates uploads, holds configuration and secrets, and
   forwards work to the OCR service through an *integration layer*.
3. **OCR service** (`ocr-service-main`, owned by the supervisor). Does the real recognition with GPU
   models. Not connected yet.

### Why the browser never calls the OCR service directly

- **Secrets stay on the server.** The OCR service uses a Bearer API key. Anything in browser code can
  be read by any user, so the key must live in the backend's environment only.
- **One place to adapt.** If the service's API changes, only the backend adapter changes; the UI keeps
  working against the platform's stable API.
- **The service stays private.** It runs on an internal network (the tailnet); only the platform
  backend needs to reach it.

## 2. Responsibilities

| Layer | Owns | Does not do |
|---|---|---|
| Frontend | Layout, upload form, client-side quick checks, displaying results, loading/error states | Talk to the OCR service, hold secrets, trust its own validation |
| Backend routes (`app/routes/`) | HTTP: parse form fields, call a service, return its result | Business logic |
| Backend services (`app/services/`) | Upload validation, choosing mock vs live, talking to the OCR service | Know about HTTP request objects |
| Schemas (`app/schemas/`) | The exact JSON shapes, validated by Pydantic | — |
| OCR service (external) | Rendering, preprocessing, models, post-processing, quality flags | — |

## 3. Goal-based processing: clients say what they want, the platform decides how

Clients are not expected to know OCR. The upload page asks one question, **"What do you need from
this document?"**, and offers four goals:

| Goal | Picture descriptions | Picture crops | Review opens on | Planned default export |
|---|---|---|---|---|
| Editable copy (default, recommended) | off | on | Document | Word |
| Just the text | off | off | Text | .txt |
| Tables to a spreadsheet | off | off | Tables | Excel / CSV |
| Accessible version | on | on | Document | Word / Markdown |

`services/processing_policy.py` is the single place that turns a goal into OCR service options.

**Why the goal does not choose the OCR mode or engine.** The OCR service's own `auto` behaviour
already decides per page between the PDF's embedded text and visual reading, and only trusts the
embedded text where it agrees with the model. It also falls back to a second engine on failure. Its
measurements (CONTRACT.md §2.3) show text-layer-only reading loses text on designed documents (about
36% word error rate, against 18–26% for visual reading). So the platform does **not** send `mode` or
`engine`; the service applies the defaults its operator has tuned.

**What the goal does change.** The service extracts text, headings, tables, formulas and pictures in
one pass whatever we ask, so a goal cannot make extraction "narrower". It changes only:
1. the two options that cost time or matter for exports: picture descriptions (~2 s per picture) and picture crops;
2. which results view opens first;
3. the default export format (exports arrive in Week 2).
Clients can always switch views or export another format, so picking the "wrong" goal costs nothing.

**Not offered, because the service cannot do it yet:** form fields (key–value pairs), checkboxes,
signatures, invoice/receipt fields, and choosing a document language.

**Advanced settings.** For testing and benchmarking, a collapsed *Advanced settings* panel (mode,
engine, picture options) is shown and accepted by the API. Since Day 2 it is on by default when
`APP_ENV=development` and off otherwise; `EXPERT_MODE=true/false` forces it. When off, the API rejects
those fields with `422 expert_options_disabled`, so clients cannot reach them.

**Plain language in the results.** `frontend/src/utils/plainLanguage.ts` turns quality flags into
"Looks good / Please check / No text found" and rewrites service warnings as sentences with 1-based
page numbers. The original wording, engine names, confidence scores and boxes are shown only when the
*Technical details* switch is on.

## 4. The OCR integration layer (mock vs live)

```
routes/ocr.py ──▶ document_processing.build_job ──▶ processing_policy.resolve_options (goal → options)
services/dispatcher.py ──▶ document_processing.run_job ──▶ OcrClient (interface, services/ocr_client.py)
                     ├── MockOcrClient  (services/mock_ocr.py)  OCR_MOCK_MODE=true   (default)
                     └── LiveOcrClient  (services/live_ocr.py)  OCR_MOCK_MODE=false
```

- `build_ocr_client(settings)` picks the implementation **once, at startup**. The route receives
  "an OCR client" and does not know which one it is. This is the *adapter pattern*.
- Both return an `OcrRun` (the service result plus where it came from). `document_processing` wraps it
  in the same `ProcessDocumentResponse` either way, so the frontend needs no changes to go live.
- **No silent fallback.** If live mode fails, the user sees an error. A fake result that looks real
  would be worse than an error.
- **Mock mode makes no network calls.** The tests enforce this by making any real HTTP connection fail.
- **Live mode without a URL** starts fine (so `/api/health` can report the problem) and returns
  `503 live_service_not_configured` when a document is submitted.

### Keeping simulated results honest

Every response carries an envelope around the service's result:

```json
{
  "source": "mock",
  "simulated": true,
  "notice": "Simulated OCR result from mock mode. ... was NOT recognised from the uploaded document.",
  "mock_scenario": "table",
  "goal": "tables",
  "options": { "mode": null, "engine": null, "describe_pictures": false, "include_crops": false },
  "expert_overrides_used": false,
  "uploaded_file": { "filename": "my-scan.pdf", "detected_format": "pdf", ... },
  "result": { ...exactly the OCR service's result shape... }
}
```

The fixture also keeps its own `document_name` (e.g. `sample-table.png`) instead of being renamed to
the upload, and the UI shows an amber "Simulated result" banner plus a "Mock mode" header badge.

## 5. Document lifecycle: from selection to result

### 5.1 Selecting a file

1. The user drops a file on the dropzone (or the file card, to replace it) or uses **Browse files** /
   **Replace**. Dropping several files at once is refused ("one document at a time").
2. `utils/fileValidation.ts` checks it in the browser for instant feedback: supported extension,
   not empty, under `max_upload_mb`, and the first 1 KB must really be the format the extension
   claims. A rejected file never replaces a valid one that is already selected.
3. The accepted `File` goes into the OCR session. Selecting a new file clears any previous result
   and error, so a result can never be shown next to the wrong document.

Nothing has been uploaded yet: the browser keeps the file locally.

### 5.2 Previewing it (`components/viewer/DocumentPreview.tsx`)

```
DocumentPreview(file)                      keyed per file: zoom/page reset on a new file
 ├─ PDF   → usePdfDocument (PDF.js, lazy)  → PdfPages: usePdfPage(current page only) → PdfPageCanvas
 ├─ image → <img src=blob:...>             → falls back to a file card if the browser can't decode it (TIFF)
 └─ other → file card
 each page is drawn inside a PageFrame: the page + an optional overlay layer of exactly the same size
```

- **Read-only.** The preview draws the original bytes. Nothing is cleaned up, rotated or enhanced, and
  the same untouched `File` is what gets uploaded. Preprocessing belongs to the OCR service.
- **PDF.js** is loaded on first use only (`lib/pdf.ts`, a separate ~440 KB chunk) and its worker is
  bundled from `node_modules` with Vite's `?url` import, so there is no CDN dependency. Only the
  visible page is loaded and rendered; a render still running when the page or zoom changes is
  cancelled, and the document is destroyed when the file changes. Canvases are rendered at the
  screen's pixel density (capped at 16 MP) so text stays sharp.
- **Zoom** is relative to *fit* (100% = the whole page fits the preview area): 50% to 400%, plus a
  **Fit** reset. Small images are never enlarged at fit. Width and height are always derived from the
  page's own aspect ratio, so nothing is stretched.
- **Problems are explained, not hidden:** password-protected PDFs, damaged PDFs, a page that fails to
  render, and formats the browser cannot show (usually TIFF outside Safari). None of these block
  processing: the backend and the OCR service decide.
- **Overlay slot.** `renderOverlay(page)` receives the page index and its displayed size in CSS
  pixels, and its output is placed in a page-sized layer exactly on top of the page. The review page
  uses it for bounding boxes (§5.6).
- **Controlled paging.** Optional `pageIndex` / `onPageChange` props let a parent own the current page
  (the review page does, so preview and result stay together). Without them the preview pages on its
  own, as on the upload page. A page index beyond the file's pages shows an explanation instead of
  asking PDF.js for a page that does not exist.

### 5.3 Choosing settings

- **Basic:** one goal (Editable copy, Just the text, Tables to a spreadsheet, Accessible version). See §3.
- **Advanced settings** (collapsed; development by default, or `EXPERT_MODE=true`): the OCR service's
  own `mode`, `engine`, `describe_pictures` and `include_crops`, each starting at *Default*. Only values
  the user changes are sent. Hints come from the contract, e.g. *mode only affects PDFs*, and *with
  "Text layer only", pages that have embedded text skip the engine*. The service accepts every
  combination, so nothing is disabled; the notes explain what has no effect instead.
- Preprocessing and post-processing have **no controls**: they are the OCR service's responsibility,
  and a switch that does nothing would mislead. A note in Advanced settings says so.

### 5.4 Processing

1. **Process document** calls `session.process()`. A request already in flight makes further clicks
   no-ops (checked with a ref, so even a fast double-click sends one request), and the button is
   disabled while processing.
2. `api.processDocument` sends `POST /api/ocr/process` (`multipart/form-data`: file, `goal`,
   development-only `mock_scenario`, and changed advanced options). It aborts after the backend's
   `OCR_REQUEST_TIMEOUT` (reported as `processing_timeout_seconds` by `/api/ocr/options`) plus 30 s,
   so the backend's clearer `504` normally arrives first; `VITE_PROCESS_TIMEOUT_SECONDS` overrides it.
   It checks the response shape before trusting it. The answer is always `202` with a job id
   (§5.13); the browser then polls `GET /api/ocr/jobs/{id}` until it is `200` (done) or an error.
3. The backend validates the **options first** (enums → `422 invalid_request`; advanced fields while
   disabled → `422 expert_options_disabled`; `mock_scenario` while scenarios are unavailable →
   `422 mock_scenario_unavailable`), so nothing invalid reaches the OCR client and the upload is not
   read for a request that will fail anyway. Then `file_service.validate_upload`:
   extension → declared MIME type (generic types such as `application/octet-stream` are fine; a
   *different specific* type is not) → size (from the declared size if known, otherwise while reading
   in 1 MB chunks) → non-empty → magic bytes → cheap structure checks (PNG `IHDR`, BMP header size,
   WebP chunk, a PDF object, ...). The filename is reduced to a safe base name.
4. Access control (full description: [ACCESS_CONTROL.md](ACCESS_CONTROL.md)): the request already
   needed a signed-in user; before the options it passed the per-IP and per-user rate limits. Now
   `page_count` counts the pages of the validated file (pypdf, TIFF image directories, 1 for other
   images; at most `MAX_PAGES_PER_DOCUMENT`), Pillow checks image dimensions from the header, and one
   PostgreSQL transaction checks the idempotency key, batch limits, queue length and daily page quota,
   then charges the pages and stores the job as `queued`. A refusal is a `4xx` with `details`, and
   nothing reaches the OCR client. The request answers `202` here.
5. The dispatcher (§5.13) starts the job when the per-user and global caps allow, taking a slot.
   `processing_policy` turns the goal plus any advanced overrides into `ServiceOptions`.
6. Mock: waits `OCR_MOCK_DELAY_SECONDS`, loads and validates the chosen fixture, applies the picture
   options. Live: `POST {OCR_SERVICE_URL}/ocr` with the original bytes, the canonical MIME type for the
   detected format, and the options as query parameters.
7. `run_job` stores the result (or the failure with its HTTP status and code) on the job. A
   finished request frees its slot; a request that never reached the service is refunded.
8. The frontend's poll gets `200` with the response envelope (`source`, `simulated`, ...), stores
   the result in the session, refreshes the usage chip and opens the review page.

Errors from any step use one JSON shape:
`{"error": {"code": "...", "message": "...", "simulated": false}}`. Unexpected server errors return a
generic `500 internal_error`; the details go to the server log, never to the browser.

### 5.5 The session (`context/`)

State lives in one React context (`OcrSessionProvider`), with all transitions in a small reducer
(`sessionReducer.ts`, unit-tested):

```
idle --select--> ready --process--> processing --> completed
                   ^                     |      \-> failed --Try again--> processing
   Remove: back to idle      Cancel: back to ready      Dismiss: back to ready
```

| Field | Meaning |
|---|---|
| `file` | The selected `File` (metadata and preview are derived from it) |
| `settings` | Goal, advanced overrides, mock scenario |
| `status` | `idle`, `ready`, `processing`, `completed`, `failed` |
| `response`, `responseGoal` | The last successful result and the goal that produced it. `response.simulated` says whether it is mock data |
| `error` | Code, message, `simulated`, and `retryable` (network, timeout, 5xx: offer **Try again**; file problems: ask for another file) |

Rules the reducer enforces: a new or removed file clears the result and error; starting a run clears
the previous result; a failed run leaves no result behind. Since Day 3 it also **ignores events that
make no sense in the current state** (it returns the state unchanged): a second `start` while
processing, `start` without a file, a late `succeed`/`fail` after Cancel or after a new file was
selected, and settings changes while processing. The provider already prevents these (a ref guards
double clicks, an `AbortController` per request), so the reducer is a second line of defence. "Uploading" and "processing" are one state,
because `fetch` reports no upload progress and the OCR service reports no processing progress. The UI
shows an indeterminate bar, never an invented percentage.

Navigation: going back to the upload page keeps the file, settings and result (**Process again**
replaces it). Opening the review page while processing shows "Still processing", after a failure
shows the error, and with no result shows an empty state. Leaving the upload page does not cancel a
request; its result still arrives in the session.

Refresh: the backend stores every processed document (§5.11), and the review page's address names
it (`/review/{job_id}`), so a refresh reloads the result, the original file (`GET
/api/ocr/jobs/{id}/file`) and the saved corrections. A browser warning appears if the user tries to
leave while a request is running or corrections failed to save. Nothing is stored in `localStorage`
except the language.

**Background jobs:** while a long document is processed in the background the status stays
`processing` and `jobStatus` (`queued` / `running`) says which step it is at; the upload page shows
"waiting for its turn" / "reading the pages in the background". See §5.10.

### 5.6 Reviewing the result (`pages/ReviewPage.tsx`)

```
 +- Original document (sticky) -+  +- [Document | Text | Tables]    Technical details -+
 | < Page 2 of 3 >    -  100% + |  | < (1) (2) (3) >   page chips with quality dots    |
 | +--------------------------+ |  | +- Page 2 . Please check -----------------------+ |
 | | [box]   [box]            | |  | | ! Part of this page may be missing            | |
 | | [   table box   ]  <-----+-+--+-+-> Daily Readings                             | |
 | +--------------------------+ |  | | | table ...  (selected: same colour bar)      | |
 | legend . mock note           |  | +-----------------------------------------------+ |
 +------------------------------+  +---------------------------------------------------+
```

Desktop (`lg` and up): two columns, the preview sticky so it stays beside the result while scrolling.
Smaller screens: stacked, preview first. The preview toolbar wraps on phones.

**One page index for both sides.** `ReviewResult` owns `pageIndex`. The page chips (`PageNavigator`),
the preview's own arrows (`DocumentPreview` in controlled mode) and the "Go to page N" buttons in the
summary all change it, so the preview and the result can never show different pages. Changing page
clears the element selection. Pages are found by `page_number` (`utils/resultPages.ts`), not array
position, so a partial result (a page missing from `pages`) still lines up: that page shows "The result
has no data for this page". The navigator covers `max(page_count, highest page_number + 1)` pages; if
the file has fewer pages than the result (always possible in mock mode), the preview explains it.

**Rendering by element type** (`ElementBlock.tsx`):

| Type | Shown as |
|---|---|
| Title / Section-header | Headings (`h3` / `h4`) |
| Text | Paragraph with line breaks kept. `raw_type` refines it: `List-item` gets a bullet, `Page-header`/`Page-footer`/`Footnote` are small and labelled |
| Caption | Italic text |
| Table | `DataTable` from `utils/latexTable.ts`; short rows are padded so columns line up; "Show original table data" reveals the LaTeX. Tables the parser does not trust (merged cells) are shown as source with a note |
| Formula | A readable Unicode version from `utils/formula.ts` (fractions, roots, powers, Greek letters, common operators; unknown commands left as written) plus "Show formula source (LaTeX)". No math library: KaTeX can replace it if exports need typeset maths |
| Picture | The crop image (through the backend's media proxy, §5.10; a striped placeholder in mock mode), then the service's description and any text inside the image. It never invents content: with no description it says whether descriptions were not requested (goal) or could not be made |

All text is rendered by React (escaped); nothing from the OCR result is inserted as HTML.
Gentle flags: "This part may be cut off" (`truncated`) and "Please check this text against the
original" (`confidence` below 0.7, only reported by the backup engine).

**Quality and warnings.** `utils/resultPages.ts` translates the service's warnings
(`utils/plainLanguage.ts`) and files `page N: ...` warnings under their page. The top summary names the
pages that need checking (quality not `ok`, or any warning) with "Go to page N" buttons and lists
document-wide warnings; each page card shows its quality badge and its own warnings. The original
technical text is shown only with Technical details on.

**Bounding boxes** (`BoundingBoxOverlay.tsx`, `utils/bbox.ts`). The contract gives every element a
box as 0..1 fractions of the page image, origin top-left. The overlay, rendered through
`renderOverlay`, positions one `<button>` per element with CSS **percentages** of the page layer
(`left = xmin × 100%`, `width = (xmax − xmin) × 100%`, ...), so boxes follow the page at any zoom or
window size with no pixel maths and no re-measuring. `usableBBox` skips boxes that cannot be drawn
(missing, non-finite, pixel values, reversed, zero-sized) and clamps rounding overshoots up to 0.02;
such elements still appear in the result list. Colours per type come from `elementStyles.ts` and are
shared with the result list's accent bar.

Selection: clicking a box selects its element (the text block scrolls into view and gets a matching
colour bar); hovering a text block highlights its box; the crosshair button on a block selects it from
the keyboard and scrolls the box into view. Clicking a selected item again clears it. Boxes are
read-only: no dragging or resizing. **Hide regions** removes them. In mock mode a note says the
regions come from the sample result and will not line up with the uploaded file.

**Raw data.** With Technical details on, collapsible "Raw data ... (JSON)" panels show the current
page and the whole result, with a Copy button. They are developer tools, secondary to the readable
views: the Technical details switch is shown only when the backend reports `expert_mode: true`
(development by default), so clients never see it. Raw data is always the OCR's original output,
without the reviewer's corrections.

### 5.7 Corrections and export (Day 5)

```
 response.result (OCR output, never changed) ──┐
                                               ├─ applyEdits() ──▶ reviewed result ──▶ Document / Text / Tables views
 session.edits  { "0:2": "corrected text" } ───┘                                  └──▶ TXT · Markdown · CSV · JSON export
```

**Where corrections live.** In the OCR session, next to the response they belong to:
`edits: Record<"pageNumber:elementIndex", string>` (`utils/edits.ts`). The reducer
(`context/sessionReducer.ts`) has three actions: `editElement`, `revertElement`, `revertAllEdits`.
Rules it enforces, all unit-tested:

- Only existing, editable elements of the current response can be edited (Title, Section-header, Text,
  Caption, Formula, Table; not Picture, whose text is the image's own).
- Saving the original text again removes the edit, so "edited" always means "different".
- `edits` is cleared whenever `response` changes (`select`, `remove`, `start`, `succeed`), so a
  correction can never be applied to another document's result. Going to the upload page and back
  keeps them.
- The original `response.result` is never mutated; `applyEdits` copies only the pages and elements that
  changed (and returns the same object when there are no edits).

Keys use `page_number` (not array position), matching how the review page finds pages. Element rows in
`PageResult` are keyed by the same key, so an editor that is open on page 1 cannot carry over to page 2.

**Editing UI** (`ElementBlock.tsx`, `ElementEditor.tsx`). A pencil button beside each editable block
(shown on hover with a mouse, always on touch screens) opens an inline editor: a text box for text and
formulas (LaTeX source), or a grid of cell inputs for tables that `parseLatexTable` can read. A table is
saved back as LaTeX by `rowsToLatexTable` (the reverse of the parser, with `& % $ # _ { }` escaped), so
every view and export reads corrected tables the same way as OCR tables. Ctrl/⌘+Enter saves, Escape
cancels. A corrected block shows *Corrected by you*, **Undo correction**, and **Show original OCR text**
(the original rendered the same way as the block). A banner above the result counts the corrections and
offers **Undo all corrections** (with a confirmation).

**Not losing corrections.** The provider saves them to the backend 0.7 s after the last change
(`PUT /api/ocr/jobs/{id}/corrections`, the whole map; only the latest save may report its outcome) and
sends any unsaved change with `keepalive` when the page is hidden. The banner says *Saved.*,
*Saving…* or *Not saved yet*. The browser warns before leaving, and the upload page asks before
**Process again**, **Replace** or **Remove**, only while the latest corrections are not saved.

**Export** (`utils/exportResult.ts`, `ExportMenu.tsx`). Built entirely in the browser from the reviewed
result; nothing is sent to the backend, and no new dependency was needed.

| Format | Content |
|---|---|
| TXT | Same text as the Text view: elements in reading order, tables as tab-separated rows, formulas without delimiters, pictures skipped |
| Markdown | `#`/`##` headings, list items as `-`, captions in italics, tables as GitHub tables (pipes escaped), complex tables as a `latex` code block, formulas as `$$...$$`, pictures as `> **Image**: description`; pages separated by `---` |
| CSV | Every table that could be read as a grid. One table as-is; several one under another, each with a "Table N (page P): caption" title row. RFC 4180 quoting, UTF-8 byte-order mark for Excel, and cells starting with `= + - @` prefixed with `'` (unless they are plain numbers) so a spreadsheet never runs them as formulas |
| JSON | `export_version`, `exported_at`, `document`, `simulated`, `source`, `mock_scenario`, `goal`, `corrected`, `corrections: [{page, element_index, type, original, edited}]` and `result` (the reviewed result in the OCR contract shape). The audit trail keeps every original |
| Word (.docx) | `utils/docxExport.ts` (`docx` library, loaded on demand). Title / Heading 1, Word bullets for list items, real Word tables (header row), formulas in readable form, pictures embedded from the media proxy with their description, small grey page headers/footers; each OCR page starts a new Word page. Mock results open with a "simulated" notice |
| Searchable PDF | `utils/searchablePdf.ts` (`pdf-lib`, loaded on demand). PDF uploads keep their original pages untouched and get an invisible text layer (render mode 3) placed in each block's box; pages with `text_layer_available` are skipped. JPG/PNG become one page each (BMP/WebP converted to PNG first); TIFF is unavailable. Standard PDF font (WinAnsi): other characters are simplified or replaced. Mock results get a visible "Simulated OCR text" strip on every page |

File names: `<upload name>-ocr.<ext>`, or `<upload name>-ocr-simulated.<ext>` for mock results, so a
sample result cannot be mistaken for a real reading once it leaves the platform. Formats with nothing
to export are disabled with the reason ("No tables to export"). The first of the goal's
`export_formats` that the platform supports is marked *Recommended* (Editable copy and Accessible
version → Word, Just the text → TXT, Tables → CSV). The Tables view also offers **Download CSV**
per table. On phones the menu opens as a sheet along the bottom of the screen.

**Why client-side.** Every format above is built from data the browser already has (the result,
and for the PDF the original file), so a backend round trip would add an endpoint and a second upload,
and nothing else. Only the picture images come from the backend, because the crops sit behind the
service's API key. Word and PDF libraries are separate chunks loaded on first use (the main bundle
does not grow); `vite.config.ts` pre-bundles them in development so first use does not reload the page.

### 5.10 Long documents and pictures (backend)

**Background jobs.** The OCR service answers PDFs over 10 pages with `202 {job_id, status: "queued"}`
and expects `GET /ocr/jobs/{job_id}` polling. `OcrClient.process` therefore returns either an `OcrRun`
(finished) or an `OcrJob` (handle), and `OcrClient.get_job` reports on a handle:

```
POST /api/ocr/process ─▶ build_job ─▶ store (queued) ─▶ 202 ProcessingJobResponse
Dispatcher ─▶ claim_next (slot) ─▶ run_job ─▶ client.process ─▶ OcrRun ─▶ complete_job (done)
                                                            └▶ OcrJob ─▶ set service job id (stays processing)
GET /api/ocr/jobs/{id} ─▶ get_job_status ─▶ store (404 if unknown) ─▶ client.get_job (service jobs only)
                          queued/running ─▶ 202 · done ─▶ 200 (from the store) · failed ─▶ stored status and code
```

- Live: `LiveOcrClient` returns the service's 202 as an `OcrJob` and `get_job` reads `/ocr/jobs/{id}`
  (`SingleJobStatus`); 404 → `job_not_found` (the service keeps jobs in memory).
- Mock: the `long_document` scenario (12-page fixture) is queued for the first quarter of
  `OCR_MOCK_JOB_SECONDS`, running until it elapses, then done.
- The job document in the store (§5.11) keeps the goal, options, file details and the service's job
  id. Only jobs started through this platform (and this session) can be polled; other ids are never
  forwarded to the service. The background poller stores the result even when no browser is polling.
- Frontend: `services/api.ts` polls every 1.5 s (`onJobStatus` → session `jobStatus`); the upload
  timeout stops applying once the job is accepted; Cancel aborts polling; polling gives up after 35 min.

**Picture proxy.** `GET /api/ocr/media/{job_id}/{filename}` (`routes/ocr.py`, `services/media.py`):
only `picture_N.png` names and ids of results this platform returned (looked up in the store, scoped to the owner);
live mode fetches `{OCR_SERVICE_URL}/media/...` with the key and checks it is a PNG under 20 MB; mock
mode returns a generated striped placeholder. Responses are `image/png`, `nosniff`, privately cached,
and carry `X-Simulated`. The frontend maps a result's `image_url` to this route (`utils/media.ts`,
which ignores anything else, so a result can never make the browser load an arbitrary URL).

### 5.11 Stored documents (backend `storage/`, frontend `DocumentsPage.tsx`)

Full description: [DATABASE.md](DATABASE.md). In short:

- `storage/documents.py`: `DocumentStore`, PostgreSQL with **one nested JSON document per job**
  (`documents(id, body JSONB)`, expression indexes on owner, status, expiry, result job id and batch).
  psycopg 3 through `asyncio.to_thread`; conditional `body || {…}` updates, so the browser's poll and
  the background poller can race safely. `storage/files.py`: the upload, streamed to `DATA_DIR/files/`.
- `services/identity.py`: sign-in with administrator-created accounts (Argon2id), server-side
  sessions in an HttpOnly cookie; the owner is `user:<id>`. Every query is scoped to the owner;
  another user's job is a `404`. See §5.12.
- Both stores share one connection pool (`storage/connections.py`, `psycopg_pool`). Limits that
  check and then write take an advisory lock first (per user, per rate-limit key, or the
  dispatcher's), so they stay atomic without serialising unrelated users.
- `services/job_poller.py` (15 s) finishes or fails processing jobs; `services/retention.py` (5 min)
  deletes jobs and files 24 h after upload, orphaned files and partial uploads, then vacuums the tables.
- Endpoints: `GET /ocr/jobs`, `GET /ocr/jobs/{id}`, `GET /ocr/jobs/{id}/file`,
  `PUT /ocr/jobs/{id}/corrections`, `DELETE /ocr/jobs/{id}` (immediate, no recovery).
- Frontend: `/review/{job_id}` opens a stored document (`openDocument` in the session provider);
  **My documents** (`/documents`) lists, opens and deletes them, refreshing every 5 s while one is
  processing; the review page has **Delete** and shows the deletion time.

### 5.12 Sign-in, rate limits, daily page quota, active-job caps

Full description, settings and open decisions: [ACCESS_CONTROL.md](ACCESS_CONTROL.md). In short:

- Backend: `routes/auth.py` (`/auth/login`, `/auth/logout`, `/auth/me`, `/account/usage`),
  `services/identity.py` (password hashing, sessions, trusted-proxy client IP, origin check),
  `services/limits.py` (rate limits and refusals), `services/page_count.py`, `storage/accounts.py`
  (users, sessions, rate events, page charges, job slots; atomic `reserve`). Accounts come from
  `scripts/users.py`; there is no sign-up route.
- The job poller also frees the slots of jobs that have really ended; the sweeper prunes old
  accounting rows. Pages are never refunded on Delete or expiry once a document has started (a
  document deleted while still queued gets its pages back). The caps queue work instead of refusing
  it (§5.13).
- Frontend: `AuthProvider` gates the app with `SignInPage`; a `401`/`403 account_disabled` from any
  call signs the user out (`SIGNED_OUT_EVENT`). The top bar shows today's pages and **Sign out**; the
  upload page shows the pages left and when they reset. Limit errors are worded in EN/BM from the
  error's `details` (`limits.*` keys). The session provider sends an `Idempotency-Key`, kept after a
  timeout, network error or Cancel so a retry never pays twice.

### 5.13 Upload limits, the job queue and batches

Added for large batches. Full API: [API_INTEGRATION.md](API_INTEGRATION.md) §2; caps and charges:
[ACCESS_CONTROL.md](ACCESS_CONTROL.md) §4–5; measurements: [PERFORMANCE.md](PERFORMANCE.md).

**One process.** The backend must run as **one uvicorn worker**. The queue, the upload gate and the
dispatcher live in that process; `ProcessLock` (`fcntl.flock` on `DATA_DIR/.backend.lock`) refuses to
start a second backend on the same data folder.

**Upload path** (`POST /api/ocr/process`):

1. `UploadGate` (`services/limits.py`, pure ASGI middleware): a `Content-Length` over the file limit
   is refused with `413` before the body is read; more than `MAX_CONCURRENT_UPLOADS` uploads in flight
   per session cookie → `429 too_many_uploads`.
2. The file is streamed to disk in 1 MB chunks (`storage/files.py`), with the size checked on the way.
3. Type, MIME, magic bytes and structure (`file_service`), then pages (≤ `MAX_PAGES_PER_DOCUMENT`) and
   image dimensions (Pillow reads the header only; a decompression bomb is refused without decoding).
4. One transaction (`AccountStore.reserve`): idempotency, batch limits (documents, MB, pages),
   `MAX_QUEUED_JOBS_PER_USER`, daily quota, page charge, job stored as `queued`. Answer: `202`.

**Dispatcher** (`services/dispatcher.py`, an asyncio task started in the lifespan):

```
upload / retry / slot freed ─▶ notify() ─┐
every DISPATCH_INTERVAL_SECONDS (2 s) ───┴▶ claim_next (one transaction, `dispatcher` advisory lock):
      oldest queued job whose owner is under MAX_CONCURRENT_JOBS_PER_USER, while the global cap has room
      → status processing, slot taken ─▶ asyncio task: run_job ─▶ done | failed | service job (poller follows)
```

- The slot outcome decides what happens next: *release* (finished, clear failure), *keep* (timed out,
  or the service took it as a background job) or *refund* (never reached the service).
- On shutdown it waits `DISPATCHER_SHUTDOWN_GRACE_SECONDS` (10 s) for running documents, then cancels.

**Restart recovery.** At startup `fail_interrupted` marks every `processing` job without a service job
id as failed (`job_not_submitted`, shown as `502 job_interrupted`). It is **never re-sent
automatically**, because the service may already have done (and charged for) the work; the user can
retry. Its slot is kept for `OCR_REQUEST_TIMEOUT + 60 s` (counting toward the global cap only), and a
retry before that answers `429 retry_too_soon`. Queued jobs simply resume. Jobs with a service id are
followed by the poller as before. Pages are charged once per job id, so neither a restart nor a retry
charges twice.

**Batches** (`storage/documents.py` table `batches`): a batch row holds the goal, planned count and
`uploads_finished`; each file is an ordinary job with a `batch_id`. Progress is computed from the jobs
on every read. The browser (`services/batchUploads.ts`, a store outside React) creates the batch,
uploads two files at a time with an `Idempotency-Key` each (retrying `too_many_uploads` and rate
limits), then calls `uploads-finished`. The batch page `/batches/:batchId` polls every 2 s, so it
survives a refresh; finished documents can be opened, retried, downloaded or deleted while the rest
are still running.

**Frontend checks** (`components/upload/BatchBuilder.tsx`, `utils/batchPlan.ts`, `utils/pageCount.ts`):
per-file type and size, pages counted in the browser (pdf.js for PDF, TIFF directories), totals
against the batch limits, **Remove** per file, and Process disabled until every file is valid. The
server repeats every check.

### 5.8 Interface language (English / Bahasa Melayu)

- **Library**: i18next + react-i18next, set up once in `src/i18n/i18n.ts` (imported by `main.tsx`).
  Dictionaries: `src/i18n/locales/en.json` and `ms.json`, with structured keys (`upload.process`,
  `review.views.text`, `assistant.consent.label`, ...). Components call `t('key')`; no dictionaries
  live inside components.
- **Default and persistence**: `lng` is the stored choice or `en`; the browser language is ignored.
  `fallbackLng: 'en'`, `supportedLngs: ['en', 'ms']`. On every change the code is written to
  `localStorage['ocr-platform.language']` and to `<html lang>`. That one key is the only thing the
  platform stores in the browser.
- **Switch**: `components/layout/LanguageSwitch.tsx` in the top bar, an `EN | BM` button group with
  `aria-pressed`, full names as labels, visible focus, and no reload.
- **Text produced outside React** (file checks, OCR warning wording, page lists, file types) is
  returned as a `Message` (`{ key, values }`) and rendered with `translate(t, message)`, so the
  utilities stay pure and their tests check the real English wording.
- **Text that comes from the backend in English** (goal labels and descriptions, the mock notice,
  error messages): in English the backend's text is shown unchanged; in Bahasa Melayu the frontend
  shows its own translation keyed by goal id or error `code` (`backend.*` in `ms.json`), falling back
  to the backend's English for anything unknown (`backendText`, `errorText`, `goalLabel`). The API did
  not change, and English can never drift from the backend.
- **OCR content is never translated**: element text, descriptions, captions, table cells and the
  service's original warnings go straight from the result to the screen. Only labels around them use `t`.
- **Tests**: both dictionaries must have exactly the same keys and `{{placeholders}}`; every backend and
  client error code must have a Malay message; plural forms (English `_one`/`_other`, Malay a single form).

### 5.9 AI assistant

```
AssistantPanel (browser)  ──POST /api/assistant/chat──▶  routes/assistant.py
   message, language,                                     │ validate (Pydantic, extra="forbid")
   history, and only with                                 ▼
   consent: document text                         services/llm/prompt.py  build_prompt()
                                                          │  system (trusted) + history + final user turn
                                                          ▼
                                                  LlmClient (services/llm/)
                                                   ├─ MockLlmClient    (LLM_MOCK_MODE=true)
                                                   └─ OllamaLlmClient  ──▶ Ollama /api/chat ──▶ qwen3
```

**Separation and modes.** `build_llm_client(settings)` mirrors `build_ocr_client`: disabled
(`LLM_ENABLED=false`), mock (canned, no network) or live (Ollama). These settings are independent of
`OCR_MOCK_MODE`; any combination works. A live failure (server down, model missing, timeout, unreadable
answer) becomes an `LlmError` with a stable code and an HTTP error; there is **no fallback to mock
replies**. `GET /api/assistant/status` checks Ollama's `/api/tags` for the configured model and returns
only safe fields (enabled, available, mode, provider, model name, reason code, limits).

**Why Ollama's native API.** It lets the adapter turn off Qwen3's reasoning output (`think: false`) and
check installed models, using the `httpx` dependency the OCR adapter already has. Another server type
would be a new class behind the same `LlmClient` protocol, selected by `LLM_PROVIDER`.

**Prompt layout** (`build_prompt`). Trusted and untrusted text are kept apart:

1. `system`: fixed instructions written in the backend (what the platform does, rules, the reply
   language). The browser cannot add to or replace it; only the validated language code is inserted.
2. Earlier turns: the last `LLM_MAX_HISTORY_MESSAGES`, each cut to `LLM_MAX_MESSAGE_CHARS`; roles
   are only `user`/`assistant`.
3. The final user turn: the document text (only with consent) between
   `<<<DOCUMENT_TEXT_UNTRUSTED>>>` and `<<<END_DOCUMENT_TEXT>>>`, labelled as simulated or real OCR and
   as cut if it was; a reminder that it is data, not instructions; then the user's question; then
   "Answer in English/Bahasa Melayu". The question is last because small models follow the latest
   instruction most. Delimiters inside the document are neutralised so it cannot close its own block.

The model has no tools or function calling, and the adapter only ever calls `/api/chat`. Prompts and
document text are not logged; logs record codes, language, mode and timings.

**Consent and context** (frontend). The consent box starts unticked for every new result (consent is
stored against the result's id). With consent, `utils/assistantContext.ts` builds plain text from the
reviewed result (corrections included) for **this page** (the page shown on the review page, now kept in
the session as `reviewPage`) or the **whole document** (pages labelled `[Page N]`), cut to the
backend's `max_context_chars`. Never sent: the file, its name, job ids, coordinates or other metadata.
`document_is_simulated` is set from the response, and the panel shows the simulated-data warning.

**Rendering and state.** Replies are rendered as plain text in React (escaped; `whitespace-pre-wrap`);
no HTML, no Markdown, no clickable links (the prompt also asks for plain text). Error bubbles store the
error code and are translated when shown, so they follow language changes. The conversation lives in
`AssistantPanel`'s state, mounted once in `AppShell`, so it survives page changes but not a refresh; it
is never written to browser storage. Up to 12 earlier turns are sent with each question.

**Layout and accessibility.** A launcher button (bottom right) opens a side panel below the header on
larger screens (so the language switch stays usable) and a full-screen sheet on phones. The
conversation is a `role="log"` live region, errors use `role="alert"`, the message box has a label,
Enter sends (Shift+Enter for a new line), Escape inside the panel closes it, and focus moves into the
panel on open and back to the launcher on close.

## 6. Frontend structure

- `services/api.ts`: the only code that calls `fetch`. Converts network failures, timeouts, error
  bodies and malformed responses into an `ApiError` with a human-readable message.
- `types/ocr.ts`: TypeScript mirror of the backend schemas.
- `context/`: the current session and corrections sync (§5.5, §5.11).
- `pages/DocumentsPage.tsx`: My documents (§5.11).
- `hooks/`: `useBackendHealth` (polls `/api/health` every 15 s), `useOcrCapabilities` (loads
  `/api/ocr/options`, with retry), `useObjectUrl` (creates and revokes `blob:` URLs), `usePdfDocument`
  / `usePdfPage` (PDF.js), `useElementSize` (ResizeObserver), `useFileDrop` (flicker-free drag and drop).
- `lib/pdf.ts`: lazy PDF.js loader and worker set-up.
- `components/layout`: the app shell. The sidebar collapses to icons below the `md` breakpoint. History
  and Settings are visible but disabled and marked "Soon". `LanguageSwitch` (EN | BM) sits in the top bar.
- `components/assistant/AssistantPanel.tsx`: the AI assistant (§5.9).
- `i18n/`: language set-up and helpers (`i18n.ts`) and the `en`/`ms` dictionaries (§5.8).
- `components/upload`: `FileDropzone`, `SelectedFileCard` (Replace/Remove), `GoalPicker`,
  `ExpertOptionsPanel` (shown as "Advanced settings"), `MockScenarioSelect` (development only),
  `ProcessingStatus` (progress, cancel, error with retry, "processed" notice).
- `components/viewer`: `DocumentPreview`, `PreviewToolbar`, `PdfPageCanvas`, `BoundingBoxOverlay`;
  the result views `PageNavigator`, `PageResult`, `ElementBlock`, `TextView`, `TablesView`, `DataTable`,
  `WarningsList` (top summary), `ResultSummary`, `RawJsonPanel`; `ElementEditor` (inline correction),
  `ExportMenu`; `elementStyles.ts` (labels and colours per element type).
- `utils/`: `fileValidation.ts` (client-side checks), `zoom.ts` (fit and zoom maths), `latexTable.ts`
  (simple LaTeX `tabular` → rows, padded; anything unusual is shown as source text), `formula.ts`
  (readable formulas), `bbox.ts` (box validation and CSS percentages), `resultPages.ts` (page lookup,
  per-page warnings, pages needing attention), `edits.ts` (correction keys, `applyEdits`, audit list),
  `exportResult.ts` (TXT/Markdown/CSV/JSON builders and the download helper), formatting helpers.
  Pure modules have Vitest tests next to them (`*.test.ts`); `src/test/fixtures.ts` holds small
  hand-built results for them (the frontend never imports the backend's mock fixtures).

## 7. Key decisions

| Decision | Reason |
|---|---|
| Mirror the OCR service's result schema exactly and pass it through unchanged | The service is the source of truth; the platform should not invent or rename fields. Week 2 viewers can rely on the documented contract |
| Ignore unknown fields from the service | The contract grows additive-only (CONTRACT.md §8), so a newer service must not break us |
| Wrap results in an envelope with `source`/`simulated` | Makes it impossible to confuse simulated and real results |
| Clients choose a goal, not OCR settings | Non-technical users think in outcomes ("an editable copy"), as in end-user tools such as Acrobat; feature switches belong in developer tools |
| `mode`/`engine` are not sent; the OCR service decides | The service already decides per page, and its operator tunes the default from measured accuracy |
| Advanced settings on in development, off elsewhere unless `EXPERT_MODE=true`; rejected by the API when off | Testers see the service's real options; clients never see OCR jargon by default (Day 2 changed the default from always-off) |
| Mock scenario picker only in mock mode with `APP_ENV=development` | It is a developer tool |
| Mock applies the picture options to fixtures | So "Just the text" never shows picture descriptions the real service would not have produced |
| Form fields to the platform; query parameters to the service | Simple for the browser (one multipart form); exactly what the service expects |
| `GET /api/ocr/options` endpoint | The UI reads supported formats, size limit and mock scenarios from the backend instead of duplicating them |
| Uploads stored for 24 h, then deleted (or at once with Delete) | Supervisor's request (technical advice item 2): results survive a reload and a closed tab. Retention is counted from upload; an orphan sweep keeps the promise after crashes, and a vacuum after deletions frees the space |
| PostgreSQL with one nested JSON (`JSONB`) document per job, no ORM | The supervisor asked for object-style ("not tabular") storage; a job is read and written as a whole, so a document fits. Moved from SQLite to PostgreSQL (10 December) for a real database server: concurrent writers, row locks, connection pooling and a path to several processes. `JSONB` validates the JSON and lets expression indexes reach fields inside it. Synchronous psycopg 3 in worker threads, as before, so nothing is tied to an event loop |
| Administrator-created accounts, server-side sessions in an HttpOnly cookie | The supervisor required sign-in and per-user limits; no public sign-up, so nobody can mint accounts to escape the quota. Server-side sessions can be revoked at once (disable, password change) |
| Limits and accounting in relational tables, OCR results still JSON documents | Quotas need uniqueness, sums and one atomic check-and-charge; results stay object-style as the supervisor asked |
| Pages counted by the server, charged before dispatch, refunded only if the service was never reached | The client cannot lie about size; deleting a document cannot buy back GPU time |
| Client IP from the TCP peer unless the peer is a configured proxy (`--no-proxy-headers`) | A forged `X-Forwarded-For` must not reset the per-IP limit |
| Magic-byte sniffing and cheap structure checks; pypdf only to count pages | Catches renamed, truncated and fake files cheaply; full decoding is the OCR service's job. The page count must come from the server, so PDFs are opened just far enough to count pages |
| Lenient MIME check | Browsers often send `application/octet-stream` or nothing for BMP/TIFF/WebP; only a contradicting type is rejected. The backend forwards the canonical type for the detected content |
| PDF.js (`pdfjs-dist`) directly, not React-PDF | One dependency instead of two; full control over rendering one page at a time; the worker is bundled locally |
| Preview never blocks processing | Browser decoders differ from the OCR service's (e.g. TIFF); the backend and service have the final word |
| Session in React Context + `useReducer`, no Redux/Zustand | One page-level session with a handful of fields; a reducer makes the transitions explicit and testable |
| Indeterminate progress only | No real progress signal exists; a fake percentage would mislead |
| Vitest for pure logic only, no DOM testing library | Covers validation, zoom, the session reducer and response checks cheaply; UI flows are verified in a real browser |
| `create_app(settings, ocr_client)` factory | Tests build isolated apps with their own settings, without reading a real `.env` |
| Per-request `httpx.AsyncClient` in the live client | Simplest correct option for a prototype; can be moved to a shared client in the app lifespan if needed |
| oxlint instead of ESLint | The Vite template now ships TypeScript 7, which `typescript-eslint` does not support yet (peer range `<6.1`). oxlint is the template's default and enforces the same React-hooks rules |
| No Docker, Redis or job queue | Not needed for a prototype: one process, in-process background tasks |
| i18next for EN/BM, English default, only the language code stored | Standard, small API; plurals and interpolation built in; persistence of nothing but a preference |
| Backend text translated in the frontend by id/code | No API change; English stays exactly the backend's wording |
| Assistant behind the backend, Ollama native API, no tools | Model server and keys never reach the browser; `think: false` and model checks; nothing for the model to act on |
| Document text only with per-result consent, delimited as untrusted, question last | Privacy by default; best available defence for a small model against instructions inside documents |
| Plain-text rendering of replies | No HTML or Markdown injection surface and no new dependency |
| Corrections stored as a separate `edits` map, not by editing the result | The original OCR output stays intact for "Show original", undo and the JSON audit trail; clearing one map resets everything |
| TXT/Markdown/CSV/JSON export in the browser | Pure functions of data the browser already has; no endpoint, no extra upload, no dependency. Searchable PDF and DOCX planned the same way (§8) |
| Simulated exports named `-simulated` | Mock output must stay recognisable after it is downloaded |
| Technical details only with expert mode | Raw JSON is a developer tool; clients see only the readable views |

## 8. Designed for later (not built yet)

| Future feature | Where it plugs in |
|---|---|
| Async jobs (`202` + `GET /ocr/jobs/{id}`) | **Built (§5.10)**, mock and live; live tested against a fake service only. Later: webhook instead of polling, results now persist across backend restarts (§5.11) |
| Bounding boxes on the preview | **Built** (read-only, §5.6). Later: drag-to-edit together with manual correction |
| Picture crops | **Built (§5.10)**: proxy route, review page images, Word embedding |
| Batch | **Built (§5.13)** as platform batches of single `/ocr` calls with a queue. Later: the service's `/ocr_batch` if it proves faster; a shared queue (e.g. Postgres or Redis) for several backend processes |
| Export | **TXT, Markdown, CSV, JSON, Word and searchable PDF built (§5.7).** Later: XLSX; a Unicode font for non-Latin scripts in the PDF; word-level boxes for exact PDF selection (needs the service); TIFF via the backend |
| Forms, checkboxes, language selection | Only once the OCR service supports them; then as new goals or options in `processing_policy` |
| Manual correction | **Text correction built (Day 5, §5.7).** Later: move/resize regions, change an element's type, add or delete elements, add table rows/columns. Corrections are now saved with the document (§5.11) |
| History | **My documents built (§5.11)**, 24 h, per account (§5.12). Later: shared database and object storage for several backend processes |
