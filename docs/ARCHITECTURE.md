# Architecture

## 1. The big picture

```
┌──────────────┐   HTTP/JSON    ┌──────────────────────────────┐   HTTP           ┌──────────────────┐
│ React app    │ ─────────────▶ │ Platform backend (FastAPI)   │ ───────────────▶ │ OCR service      │
│ (browser)    │  /api/...      │                              │  POST /ocr       │ (ocr-service-main│
│              │ ◀───────────── │  routes → services → client  │ ◀─────────────── │  on the GPU host)│
└──────────────┘                └──────────────┬───────────────┘                  └──────────────────┘
                                               │ HTTP  /api/chat, /api/tags
                                               ▼
                                 ┌────────────────────────────┐
                                 │ LLM adapter → Ollama →Gemma│
                                 └────────────────────────────┘
```

There are three separate programs:

1. **Frontend** (React, runs in the browser). Shows the upload form and the results. It only ever
   talks to *our* backend.
2. **Platform backend** (FastAPI, this repo). Validates uploads, holds configuration and secrets, and
   forwards work to the OCR service through an *integration layer*.
3. **OCR service** (`ocr-service-main`, owned by the supervisor). Does the real recognition with GPU
   models. Every result comes from it; the platform has no sample-data mode.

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
| Frontend | Layout, upload form, client-side quick checks, displaying results, loading/error states, downloading exports | Talk to the OCR service, hold secrets, trust its own validation, build export files |
| Backend routes (`app/routes/`) | HTTP: parse form fields, call a service, return its result | Business logic |
| Backend services (`app/services/`) | Upload validation, unlocking password-protected PDFs, processing policy, talking to the OCR service, generating exports (`services/exports/`, pure and synchronous) and background ZIPs (`export_worker.py`), key-information rules (`services/fields/`), AI document tools (`services/ai_tools/`) | Know about HTTP request objects |
| Schemas (`app/schemas/`) | The exact JSON shapes, validated by Pydantic | — |
| OCR service (external) | Rendering, preprocessing, models, post-processing, quality flags | — |

## 3. Goal-based processing: clients say what they want, the platform decides how

Clients are not expected to know OCR. The upload page asks one question, **"What would you like to
do with your document?"**, and offers five goals as cards, in this order:

| Goal (`id`) | Picture descriptions | Picture crops | Review opens on | Suggested exports (recommended first) |
|---|---|---|---|---|
| Editable document (`editable_copy`; default, recommended) | off | on | Document | Word, Markdown, HTML, JSON |
| Just the text (`text_only`) | off | off | Text | .txt, Markdown, Word |
| Searchable PDF (`searchable_pdf`) | off | off | Document | PDF |
| Tables to a spreadsheet (`tables`) | off | off | Tables | Excel, CSV, JSON |
| Screen-reader friendly (`accessible`) | on | on | Document | HTML, Word |

*Extract key information* (`key_information`) was removed from the upload page on 14 December 2026
(client decision): it is no longer listed by `GET /api/ocr/options` (`GoalPolicy.listed=False`).
The id stays valid, so stored jobs and API clients that still send it keep working. Key information
is found on any document from the review page with **Find key information**, where the document
type and own fields are chosen (§5.15). `GoalInfo.available` / `unavailable_reason` and
`422 goal_unavailable` (`require_available_goal`) remain for any future goal that is listed before it
works; none is at the moment. Goal ids never change (stored documents refer to them); only the
labels were renamed. The Malay labels are in `ms.json` under `backend.goals`.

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
3. which export format is marked *Recommended* (the first of the goal's `export_formats` that is
   available for the document).
Clients can always switch views or export any other available format, so picking the "wrong" goal
costs nothing. *Searchable PDF* asks the service for nothing extra: it is the same extraction, with
the PDF export recommended.

**Picture options (Priority 2).** Below the goals, a collapsed *Additional options* disclosure
(`components/upload/PictureOptionsPanel.tsx`, also in the batch builder) offers two unticked boxes,
*Extract pictures and figures* and *Describe pictures in words* (its hint says it is slower, about
2 seconds per picture), when the goal's `picture_options` is true (every goal except *Searchable PDF*). They are
sent as `extract_pictures` / `describe_pictures` (batches: body fields, stored on the batch) and
`resolve_options` applies them after the goal and any Advanced settings as `PictureOptions`: they
can only turn `include_crops` / `describe_pictures` on, never off. They are not Advanced settings, so
clients can use them with `EXPERT_MODE=false`. Nothing else is offered there: formulas are always
read by the service and forms are read by the platform's rules.

**Not offered as service options, because the service cannot do them:** signatures and choosing a
document language. Form fields and checkboxes are **partly** covered since Priority 2, by the
platform's own rules over the recognised text (§5.15), not by the service: form fields are labelled
lines and two-cell table rows, and checkboxes are found only where the OCR model wrote a box as a
glyph (`☐`, `☒`, `[x]` ...). The service has no checkbox element, so a tick the model returned some
other way is missed (on 2026-12-14 one ticked box on a synthetic form came back as a picture).
Invoice, receipt and other fields also come from those rules (*Extract key information*, §5.15).

**Advanced settings.** For testing and benchmarking, a collapsed *Advanced settings* panel (mode,
engine, picture options) is shown and accepted by the API. Since Day 2 it is on by default when
`APP_ENV=development` and off otherwise; `EXPERT_MODE=true/false` forces it. When off, the API rejects
those fields with `422 expert_options_disabled`, so clients cannot reach them. The same switch
(`expert_mode` in `/api/ocr/options`) controls the review page's *Technical details* panel; the
deployed server sets `EXPERT_MODE=false`, so clients see neither.

**Plain language in the results.** `frontend/src/utils/plainLanguage.ts` turns quality flags into
"Looks good / Please check / No text found" and rewrites service warnings as sentences with 1-based
page numbers. The original wording, engine names, confidence scores and boxes are shown only when the
*Technical details* switch is on.

## 4. The OCR integration layer

```
routes/ocr.py ──▶ document_processing.build_job ──▶ processing_policy.resolve_options (goal → options)
services/dispatcher.py ──▶ document_processing.run_job ──▶ OcrClient (interface, services/ocr_client.py)
                     └── LiveOcrClient  (services/live_ocr.py)  ──▶ OCR_SERVICE_URL
```

- `build_ocr_client(settings)` builds the client **once, at startup**. The route receives
  "an OCR client" through the interface (the *adapter pattern*), which is also how the tests point the
  same `LiveOcrClient` at a fake service.
- `process` returns an `OcrRun` (the service result) or an `OcrJob` (a background job, §5.10);
  `document_processing` wraps a finished result in a `ProcessDocumentResponse`.
- **No fallback.** If the service fails, the user sees an error. A fake result that looks real would be
  worse than an error, so the application has no fixtures and no stand-in client (mock mode was removed
  on 2026-12-11).
- **Without `OCR_SERVICE_URL`** the backend starts with a warning (so `/api/health` can report
  `ocr_service: "not_configured"`) and returns `503 live_service_not_configured` when a document is
  submitted.
- **Health.** `/api/health` reports the service's own `GET /health` (`ready`, `degraded`,
  `unreachable`), cached a few seconds; the header shows *OCR service unavailable* / *partly
  unavailable* when it is not `ready`.
- **Tests** use `backend/tests/fakes/`: a fake OCR service and fake Ollama that the real clients talk
  to in-process (or over HTTP via `python -m tests.fakes.serve` for the browser walkthroughs). See
  [API_INTEGRATION.md](API_INTEGRATION.md) §3.

### The response envelope

Every response carries an envelope around the service's result:

```json
{
  "status": "completed",
  "job_id": "...",
  "goal": "tables",
  "options": { "mode": null, "engine": null, "describe_pictures": false, "include_crops": false },
  "expert_overrides_used": false,
  "uploaded_file": { "filename": "my-scan.pdf", "detected_format": "pdf", ... },
  "result": { ...exactly the OCR service's result shape... }
}
```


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

- **Basic:** one goal (Editable document, Just the text, Searchable PDF, Tables to a spreadsheet,
  Screen-reader friendly). See §3. On the review page, **Find key information** and
  `FieldRequestEditor` add a **Document type** select (8 categories) and own fields (chips, at most 20,
  60 characters each), sent as `field_category` and repeated `custom_field` (batches: in the batch body).
- **PDF password** (`PdfPasswordField`, only for a PDF that PDF.js reports as needing a password): §5.17.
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
   and changed advanced options). It aborts after the backend's
   `OCR_REQUEST_TIMEOUT` (reported as `processing_timeout_seconds` by `/api/ocr/options`) plus 30 s,
   so the backend's clearer `504` normally arrives first; `VITE_PROCESS_TIMEOUT_SECONDS` overrides it.
   It checks the response shape before trusting it. The answer is always `202` with a job id
   (§5.13); the browser then polls `GET /api/ocr/jobs/{id}` until it is `200` (done) or an error.
3. The backend validates the **options first** (enums → `422 invalid_request`; advanced fields while
   disabled → `422 expert_options_disabled`), so nothing invalid reaches the OCR client and the upload is not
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
6. `LiveOcrClient` sends `POST {OCR_SERVICE_URL}/ocr` with the original bytes, the canonical MIME type for the
   detected format, and the options as query parameters.
7. `run_job` stores the result (or the failure with its HTTP status and code) on the job. A
   finished request frees its slot; a request that never reached the service is refunded.
8. The frontend's poll gets `200` with the response envelope (`goal`, `options`, `result`, ...), stores
   the result in the session, refreshes the usage chip and opens the review page.

Errors from any step use one JSON shape:
`{"error": {"code": "...", "message": "...", "details": {...}}}` (`details` only where useful, e.g. limits). Unexpected server errors return a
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
| `settings` | Goal, advanced overrides |
| `status` | `idle`, `ready`, `processing`, `completed`, `failed` |
| `response`, `responseGoal` | The last successful result and the goal that produced it |
| `error` | Code, message, and `retryable` (network, timeout, 5xx: offer **Try again**; file problems: ask for another file) |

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
 +- Original document (sticky) -+  +- [Document | Text | Tables | Key information]  Technical details -+
 | < Page 2 of 3 >    -  100% + |  | < (1) (2) (3) >   page chips with quality dots    |
 | +--------------------------+ |  | +- Page 2 . Please check -----------------------+ |
 | | [box]   [box]            | |  | | ! Part of this page may be missing            | |
 | | [   table box   ]  <-----+-+--+-+-> Daily Readings                             | |
 | +--------------------------+ |  | | | table ...  (selected: same colour bar)      | |
 | legend                       |  | +-----------------------------------------------+ |
 +------------------------------+  +---------------------------------------------------+
```

Desktop (`lg` and up): two columns, the preview sticky so it stays beside the result while scrolling.
Smaller screens: stacked, preview first. The preview toolbar wraps on phones.

**Views** (`utils/fields.ts` `resultViews`): Document and Text always; **Tables** only when the result
has Table elements; **Key information** only when `response.fields` is not null (§5.15). A goal's
`result_view` that is not offered falls back to Document. For goals other than key information, a
**Find key information** button runs `POST /fields/extract` with the `general` type and opens the
Key information view. The **AI document tools** section (`components/ai/AiToolsPanel.tsx`, §5.16)
sits below the result, separate from the chat assistant and from the OCR content.

**One page index for both sides.** `ReviewResult` owns `pageIndex`. The page chips (`PageNavigator`),
the preview's own arrows (`DocumentPreview` in controlled mode) and the "Go to page N" buttons in the
summary all change it, so the preview and the result can never show different pages. Changing page
clears the element selection. Pages are found by `page_number` (`utils/resultPages.ts`), not array
position, so a partial result (a page missing from `pages`) still lines up: that page shows "The result
has no data for this page". The navigator covers `max(page_count, highest page_number + 1)` pages; if
the file has fewer pages than the result, the preview explains it.

**Rendering by element type** (`ElementBlock.tsx`):

| Type | Shown as |
|---|---|
| Title / Section-header | Headings (`h3` / `h4`) |
| Text | Paragraph with line breaks kept. `raw_type` refines it: `List-item` gets a bullet, `Page-header`/`Page-footer`/`Footnote` are small and labelled |
| Caption | Italic text |
| Table | `DataTable` from `utils/latexTable.ts`; short rows are padded so columns line up; "Show original table data" reveals the LaTeX. Tables the parser does not trust (merged cells) are shown as source with a note |
| Formula | A readable Unicode version from `utils/formula.ts` (fractions, roots, powers, Greek letters, common operators; unknown commands left as written) plus "Show formula source (LaTeX)". No math library: KaTeX can replace it if exports need typeset maths |
| Picture | The crop image (through the backend's media proxy, §5.10), then the service's description and any text inside the image. It never invents content: with no description it says whether descriptions were not requested (goal) or could not be made |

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
read-only: no dragging or resizing. **Hide regions** removes them.

**Raw data.** With Technical details on, collapsible "Raw data ... (JSON)" panels show the current
page and the whole result, with a Copy button. They are developer tools, secondary to the readable
views: the Technical details switch is shown only when the backend reports `expert_mode: true`
(development by default), so clients never see it. Raw data is always the OCR's original output,
without the reviewer's corrections.

### 5.7 Corrections and export (Day 5)

```
 response.result (OCR output, never changed) ──┐
                                               ├─ applyEdits() ──▶ reviewed result ──▶ Document / Text / Tables views
 session.edits  { "0:2": "corrected text" } ───┘
        │ saved (PUT .../corrections)
        ▼
 stored job (result + corrections) ──▶ backend services/exports (corrections applied there) ──▶ every export file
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

**Export** (server side since Priority 0; §5.14). The browser builds no files: `ExportMenu.tsx` first
flushes any unsaved corrections, then downloads `GET /api/ocr/jobs/{id}/export?format=&language=`
through `services/api.ts` (`downloadExport`) and saves the blob under the name from the
`Content-Disposition` header. The backend package `app/services/exports/` applies the saved
corrections to the stored result and writes the file; one module per format:

| Format | Module | Content |
|---|---|---|
| TXT | `text.py` | Elements in reading order, blocks separated by a blank line, tables as tab-separated rows, formulas in readable Unicode, pictures skipped |
| Markdown | `markdown.py` | `#`/`##` headings, list items as `-`, captions in italics, tables as pipe tables (pipes escaped), merged-cell tables flattened (header rows joined into one, a merged data cell's text in its first cell), never raw HTML; a table that is not a grid as a `latex` code block; formulas as `$$...$$`; pictures as a labelled generated-description blockquote; pages separated by `---`; key information (when extracted) first as pipe tables, then a rule |
| CSV | `csv_export.py` | One table per file, RFC 4180, UTF-8 with BOM; merged cells keep their text in the first cell; cells starting with `= + - @`, tab or CR get a leading `'` (unless they are plain numbers) so a spreadsheet never runs them. Several tables → a ZIP of one CSV per table; `table=N` → that table only. With key information (and no `table`): the key-information CSV (field, value, normalised, source, page, evidence), or a ZIP of it plus `line-items.csv` |
| JSON | `json_export.py` | `export_version` (2), a `schema` note, `document`, `goal`, `exported_at`, `corrected`, `corrections` (page, element, type, original, corrected) and `result` (corrections applied). No owner, storage paths, service job id or media URLs (a picture's `image_url` becomes `image`, its name in the images export). With key information: `fields` (the reviewed key information) |
| HTML | `html.py`, `mathml.py` | One self-contained page: no scripts or external resources (CSP meta tag), all text escaped. Structure for screen readers: everything in `<main>`; a `<nav>` table of contents when there are 3+ headings; heading levels never skip (file name and Title `<h1>`, page headings and Section-headers `<h2>`); one `<section>` per page; tables with `<caption>` and `scope`; formulas as MathML (`<math display="block" alttext="...">` from `latex2mathml`, parsed and rebuilt from an allow-list of MathML elements and attributes; on any error, anything outside the list, or over 50 kB, the earlier readable text with `role="math"` and `aria-label`), the LaTeX in `<details>`; pictures as `<figure>` (crop as a `data:` URL) with the document's caption in `<figcaption>` and generated descriptions labelled "(generated)" and styled apart; page headers/footers/footnotes visibly labelled. Key information (when extracted) as a section with a table before the pages |
| Word (.docx) | `docx_export.py` (python-docx) | Title style (outline level 1) and Section-headers as Heading 2 under a Title, else Heading 1 (no skipped levels); Caption style for captions; Word bullets; real Word tables (header row repeated with `w:tblHeader`, bold, merged cells); formulas in readable form; picture crops (≤ 6 in wide) with the generated description as alt text and as a paragraph labelled "(generated)" in its own "Generated description" style; page headers/footers/footnotes small, grey and labelled; core properties title and language; each OCR page starts a new Word page. Key information (when extracted) first, under Heading 1, as a table with a repeating header row |
| Excel (.xlsx) | `xlsx.py` (openpyxl) | A Summary sheet (document, pages, goal, date, index of tables) plus one sheet per table ("Table 1 (p1)"), header row bold and frozen, merged cells merged. Numbers only when unambiguous (no leading-zero identifiers, long digit runs or text with letters; dates only `YYYY-MM-DD`). No formula cells: text is stored as strings with Excel's quote prefix. With key information: "Key information" (Field, Value, Normalised, Source, Page, Evidence; a missing field as one row with source "Not found") and "Line items" sheets right after Summary; available when there are tables **or** key information |
| Searchable PDF | `pdf.py` (reportlab + pypdf + Pillow) | PDF uploads keep their original pages (cloned, not re-rendered) and get an invisible text layer (render mode 3) in each block's box, mapped through CropBox and `/Rotate`; pages with `text_layer_available` are skipped. PNG, JPEG, BMP, WebP and TIFF (multi-page TIFF included) become one page per frame, sized from the image DPI (96 if none); JPEGs are embedded unchanged. Font: reportlab's bundled Vera subset with a ToUnicode map (Latin-1, Malay, common symbols, readable maths); CJK, Arabic and Tamil are not supported. Block-level placement only (one box per block); JPEG EXIF orientation is not applied; a password-protected PDF is stored unlocked at upload (§5.17), so its searchable PDF is not password-protected; any other encrypted PDF only if it opens with an empty password |
| LaTeX (.tex) | `latex.py` | One standalone file for pdflatex (packages limited to inputenc, fontenc, lmodern, amsmath, amssymb, array, makecell, multirow, graphicx, hyperref). `\title` + `\maketitle`; `\clearpage` and `% Page N` between pages; Title `\section*`, Section-header `\subsection*`, Caption `\textit{}`, lists as `itemize`; tables and formulas from the OCR only when every command is on the allow-list (else rebuilt or escaped, see below); pictures as a framed placeholder with the labelled generated description; key information first. Characters pdflatex cannot set with these packages are dropped (a comment says so). **pdflatex compilation is unverified** (no TeX on the development machine or the server; the compile test is skipped) |
| AI knowledge base (.jsonl) | `knowledge_base.py` | A document record, then chunks (`kind` text/table/picture/formula/key_information) with 1-based `page`/`pages`, the heading path `section`, 0-based `elements`, `generated` and `corrected`; text packed up to 1,500 characters per heading and page; deterministic bytes; no owner or user ids; page headers and footers left out |
| Images (.zip) | `images.py` | The picture crops as `page-P-picture-N.png` plus `descriptions.txt` (caption, generated description, text in the image). A single download since Priority 2 (before, batch ZIPs only) |

**Untrusted LaTeX in the LaTeX export.** Formula and table LaTeX comes from the OCR model, and a
scanned page could carry `\input{/etc/passwd}` or `\write18`. `latex.py` passes it through only
when every command is on a small allow-list (maths: Greek letters, operators, `frac`, `sqrt`, `sum`,
`int`, `left`/`right`, accents, `mathrm`/`mathbf`/`text` ...; tables: `hline`, `cline`,
`multicolumn`, `multirow`, `textbf`, `thead`, `makecell` ...), `\begin`/`\end` name only a few
maths/table environments, braces balance, and there is no `%`, `#`, `^^` or non-ASCII character.
Anything else is written as escaped text, so `\input`, `\include`, `\write`, `\read`, `\openout`,
`\immediate`, `\def`, `\catcode`, `\csname`, `\usepackage` and `\documentclass` never come from
document content (injection tests in `tests/test_exports_latex.py`). MathML in the HTML export is
treated the same way: `latex2mathml` copies some input through (`\href` → an `href` attribute), so
its output is rebuilt from an allow-list with no `href`, event handlers, `<script>` or `<style>`.

Labels the exporter adds ("Page 1", "Table 1", sheet names, image labels) are English or Malay
(`language=en|ms`; the frontend sends the interface language). Document text is never translated.
File names: `<upload name>-ocr.<ext>` (`-ocr-tables.zip`, `-ocr-table-N.csv`, `-ocr-images.zip`,
`-ocr-key-information.csv` / `.zip`, `-ocr-knowledge-base.jsonl`, `-ocr.tex`). Form fields and
checkboxes (§5.15), when present, are added to every key-information part: JSON `fields`, Excel
sheets "Form fields" and "Checkboxes", `form-fields.csv` / `checkboxes.csv` in the key-information
CSV ZIP, sections in Markdown, HTML, Word and LaTeX, and lines of the knowledge base's
`key_information` chunk (`fields_export.form_lines` / `checkbox_lines`). The tick state is written
in words ("Ticked"/"Not ticked"), not only as a glyph, with the note that a tick the OCR could not
read may be missing. Key-information rows come from `exports/fields_export.py`
(reviewed values, pages 1-based, source labels such as "From the document", "Suggested by AI (found
in document)", "AI-inferred (not found in document text)", "Entered by user", "Not found", in English
or Malay). No accessibility standard conformance (WCAG, PDF/UA) is claimed for any export.

**Availability.** `ProcessDocumentResponse.exports` lists all eleven formats with `available` and a
`reason`: `no_tables`, `no_text`, `no_positions` (PDF: no usable box), `original_missing` (PDF: the
upload is gone), `unsupported_source` (PDF: the source cannot be rebuilt), and, from the download
itself, `table_not_found`; `no_images` applies to the "images" format. `ExportMenu` (via
`utils/exportOptions.ts`) shows the eight main formats in a fixed order (Word, PDF, Excel, TXT,
Markdown, CSV, JSON, HTML), then a *More formats* disclosure (collapsed by default, keyboard
operable) with LaTeX (.tex), AI knowledge base (.jsonl) and Pictures (.zip) (`MORE_EXPORT_FORMATS`
in `types/ocr.ts`). It marks the first available format of the goal's `export_formats` as
*Recommended*, and disables unavailable ones with a translated reason. The Tables view's **Download CSV** per table
uses `&table=N`. On phones the menu opens as a sheet along the bottom of the screen.

**Why server-side.** Word, PDF and Excel need mature libraries (python-docx, openpyxl, reportlab);
the server already holds the original upload (for the searchable PDF, TIFF included, which browsers
cannot decode), the picture crops and the saved corrections; long documents no longer load the
browser; and batches can be zipped in the background (§5.14). The `docx` and `pdf-lib` npm packages
and the browser generators (`docxExport.ts`, `searchablePdf.ts`, `exportResult.ts`) were removed.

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

- `LiveOcrClient` returns the service's 202 as an `OcrJob` and `get_job` reads `/ocr/jobs/{id}`
  (`SingleJobStatus`); 404 → `job_not_found` (the service keeps jobs in memory).
- In tests, the fake service's `long_document` file name gives a 12-page background job that is
  queued, running, then done after `--job-seconds`.
- The job document in the store (§5.11) keeps the goal, options, file details and the service's job
  id. Only jobs started through this platform (and this session) can be polled; other ids are never
  forwarded to the service. The background poller stores the result even when no browser is polling.
- Frontend: `services/api.ts` polls every 1.5 s (`onJobStatus` → session `jobStatus`); the upload
  timeout stops applying once the job is accepted; Cancel aborts polling; polling gives up after 35 min.

**Picture proxy.** `GET /api/ocr/media/{job_id}/{filename}` (`routes/ocr.py`, `services/media.py`):
only `picture_N.png` names and ids of results this platform returned (looked up in the store, scoped to the owner);
the backend fetches `{OCR_SERVICE_URL}/media/...` with the key and checks it is a PNG under 20 MB.
Responses are `image/png`, `nosniff` and privately cached. The frontend maps a result's `image_url` to this route (`utils/media.ts`,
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
  deletes jobs and files 24 h after upload, orphaned files and partial uploads, expired ZIP exports
  and stray export files (§5.14), expired AI tool tasks (§5.16), then vacuums the tables.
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
dispatcher live in that process; `ProcessLock` (an exclusive lock on `DATA_DIR/.backend.lock`:
`fcntl.flock` on Linux/macOS, `msvcrt.locking` on Windows for local development) refuses to start a
second backend on the same data folder.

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

### 5.14 Server-side exports and background ZIPs (Priority 0)

Full API: [API_INTEGRATION.md](API_INTEGRATION.md) §2. Formats: §5.7.

**Single download** (`routes/exports.py`, `GET /api/ocr/jobs/{id}/export?format=&table=&language=`):
per-user rate limit (`EXPORT_RATE_LIMIT_PER_MINUTE`, `429 rate_limited`), owner check, availability
check, picture crops prefetched from the OCR service (only for docx/html/images), then
`write_export` runs in a worker thread (at most `EXPORT_SINGLE_CONCURRENCY` at once; others wait)
into a scratch file under `DATA_DIR/exports/tmp/`, which is deleted once it has been sent.

**Background ZIPs** (`services/export_worker.py`, an asyncio task started in the lifespan like the
dispatcher):

```
POST /api/ocr/exports ─▶ checks (format, job_ids xor batch_id, ≤ EXPORT_MAX_DOCUMENTS, all owned)
   ─▶ store exports row (queued; expires_at = earliest expires_at of its documents)
   ─▶ ≤ EXPORT_MAX_ACTIVE_PER_USER active, else 429 export_limit ─▶ 202 ExportJob ─▶ worker.notify()
worker: claim_next_export (oldest queued, ≤ EXPORT_CONCURRENCY at once) ─▶ for each document:
   load (owner only) ─▶ skipped (not_found, not_done, export_unavailable:<reason>)
                     └▶ generate in a worker thread ─▶ copy into <id>.zip.part ─▶ store counts
   ─▶ OCR_Batch_Results/batch_summary.json ─▶ fsync ─▶ rename to <id>.zip ─▶ done
```

- ZIP layout: `OCR_Batch_Results/<unique safe name>.<ext>` per document (CSV: `<name>-table-N.csv`;
  images: `<name>-images/...`) plus `OCR_Batch_Results/batch_summary.json` (`export_id`, `batch_id`,
  `format`, counts and one item per document with `status` exported|failed|skipped and `reason`).
  Duplicate names get " (2)"; names never come from paths. One failing document never stops the rest.
- Progress is the real count of documents handled (`completed`, `failed`, `skipped` of `total`),
  stored after each document.
- Files (`storage/export_files.py`): `DATA_DIR/exports/<export_id>.zip`, `.zip.part` while building,
  `tmp/<random>.tmp` scratch files. Names are ids, never user file names.
- Deleted or expired while building → the next progress update notices and the partial file is
  removed. On shutdown running builds are cancelled; at startup `recover` puts `running` exports back
  to `queued` and removes partial files.
- Retention (`services/retention.py`): the sweeper deletes expired exports and their files, and
  removes files in `DATA_DIR/exports` that no export owns (ZIPs of deleted exports, partial ZIPs
  nothing is building, scratch files older than an hour). Deleting a document or a batch deletes
  every export that contains one of its documents (`forget_exports_of` in `routes/ocr.py`).
- Logs carry export ids, job ids, counts and exception class names only, never file names or content.
- Frontend: `components/exports/ZipExportPanel.tsx` on the batch page and on My documents: select
  documents (one, several, all completed), pick a format (any of the eleven, LaTeX, knowledge base and *Images* included), start, show
  "N of M documents", download when done. It lists the user's exports (`GET /api/ocr/exports`), so it
  survives a refresh. API calls in `services/api.ts` (`createExport`, `listExports`, `getExport`,
  `downloadExportZip`); format list and progress text in `utils/exportOptions.ts`.
- CORS exposes `Content-Disposition` and `Retry-After`, so a page on another origin can read the
  export file name and the wait after a 429.

### 5.15 Key information (Priority 1)

Full API: [API_INTEGRATION.md](API_INTEGRATION.md) §2 "Key information".

```
upload (goal key_information, field_category, custom_field...) ─▶ job["field_request"]
OCR result stored ─▶ fields_on_completion (worker thread) ─▶ rules.extract_fields ─▶ job["fields"]
                     (same atomic write as the result; a rules failure never fails the OCR job)
POST .../fields/extract (any goal) ─▶ rules again on the corrected text ─▶ fields + field_request
PUT  .../fields/corrections ─▶ job["field_corrections"] (replaced as a whole)
GET  job / exports ─▶ reviewed_fields(job) = rule output with the corrections laid over it
```

- **Catalogue** (`services/fields/catalogue.py`): 8 categories (`general`, `invoice`, `receipt`,
  `purchase_order`, `financial`, `application_form`, `government_form`, `custom`), each a list of
  built-in fields (key, kind, multiple, English and Malay labels). Own fields (at most 20, 1–60
  characters, unique ignoring case) are added to any category as `custom:1`, `custom:2`...; `custom`
  has only those.
- **Rules** (`services/fields/rules.py`): a pure, deterministic function with no model and no I/O.
  It reads the reviewed result (text corrections applied) and finds "Label: value" lines, labelled
  line starts and two-cell table rows, matched against English and Malay synonyms, plus pattern
  detectors (dates, amounts with currency, e-mails, phone numbers, MyKad numbers, organisation
  suffixes, Malaysian addresses with postcode and state). Line items (invoice, receipt, purchase
  order) come from a table whose header has a description column and at least one numeric column.
  **Nothing is invented:** every value is document text with its page, element and evidence line; a
  field not found is `status: "missing"` with no value. `normalized` is given only when certain (ISO
  date, plain decimal); an ambiguous date such as 03/04/2024 keeps `normalized: null`.
- **Storage:** `field_request`, `fields` and `field_corrections` sit in the job body beside `result`
  and `corrections` (never inside them), left out of the My documents listing, and deleted with the
  job. `reviewed_fields` (`services/fields/model.py`) keeps each field's `original_values` and a
  `corrected` flag, so any field can be reset. "Extract again" keeps the corrections of fields that
  still exist.
- **Sources** of a value: `document` (rules), `user` (edited), `ai` (an accepted AI suggestion whose
  evidence was found on the page) or `ai_inferred` (accepted but not found in the text).
- **Form fields and checkboxes (Priority 2,** `services/fields/forms.py`**).** Two more pure,
  deterministic readers over the same reviewed result, run by `extract_fields`:
  - `form_fields` (categories `application_form`, `government_form`, `general`; `null` for the
    others): every `Label: value` line (label ≤ 8 words and 60 characters) and every two-cell table
    row, in reading order, de-duplicated, at most 300. Read-only: the user corrects the OCR text and
    extracts again.
  - `checkboxes` (any category, `null` when none): boxes written as glyphs (`☐ □ ▢ ❏ [ ] ( )`
    unchecked; `☑ ☒ ✓ ✔ ✗ ✘ ⊠ ■ [x] [X] [✓] (x)` checked), several per line, with a label and a
    group (`Gender:` before the glyphs on the line, or a short `Label:` line just before, English or
    Malay). The built-in `selected_answers` field now uses this detector. Ticks can be corrected:
    `field_corrections.checkboxes = {id: {"checked": bool}}`, and `reviewed_fields` adds
    `checked` (reviewed), `original_checked` and `corrected`. "Extract again" keeps a tick only for
    the same box (same id, label, group, page and element).
  - **Limit, said in the UI and the exports:** the OCR contract has no checkbox element, so only
    glyphs are read. Live evidence (2026-12-14, synthetic form): the model wrote `☐ Female`,
    `☐ Yes`, `☒ No`, `☑ I agree to the terms` and `[x] Email [ ] Phone` as text, but returned one
    ticked box as a `Picture` with its label alone, so that tick is missing. The fake scenario
    `checkbox_form` reproduces this.
- **Frontend:** `components/viewer/KeyInformationView.tsx` (document type, own fields, Extract again;
  fields with values, source badge, page link that selects the element on the preview, evidence;
  inline edit, *Not in document*, *Reset to original*; editable line items; *Ask AI to fill missing
  fields* through the consent dialog, with Accept/Reject per suggestion; a read-only *Form fields*
  table (Label, Value, Page link, Evidence) with the hint to correct the text and extract again; a
  *Checkboxes* list grouped by group, each a native checkbox the user can toggle to correct it,
  saved with the existing corrections through `PUT .../fields/corrections`, with a *Corrected* badge
  and the note that a tick the OCR could not read may be missing) and
  `components/upload/FieldRequestEditor.tsx` on the upload page and batch builder.
- Logs: only the exception class when the rules fail; never values.

### 5.16 AI document tools (Priority 1)

Full API: [API_INTEGRATION.md](API_INTEGRATION.md) §2 "AI document tools".

```
ConsentDialog (every run, unless "Don't ask me again" was chosen in this browser) ─▶ POST /api/ocr/jobs/{id}/ai {tool, consent: true, language, params}
   ─▶ checks (consent, model configured, params, rate limit, owner, done, length, active cap)
   ─▶ ai_tasks row (queued; expires with the job) ─▶ AiWorker.notify()
AiWorker (≤ AI_CONCURRENCY): claim ─▶ reviewed text per page ─▶ tools.RUNNERS[tool]
   ─▶ chunks of ≤ AI_CHUNK_CHARS ─▶ LlmClient.chat(json_schema=...) ─▶ validate (retry once)
   ─▶ verify citations/evidence against the page text ─▶ result, model, pages_used (done | failed)
```

- **Code:** `routes/ai_tools.py`, `schemas/ai_tools.py`, `services/ai_tools/` (`text.py` page text,
  chunking, retrieval and language detection; `prompts.py`; `results.py` reply schemas and
  verification; `tools.py` one runner per tool; `worker.py`), `storage/ai_tasks.py` (table
  `ai_tasks`). The Ollama adapter sends a JSON schema as `format` (structured output, temperature 0.1).
- **Tools:** summary (map-reduce over chunks), translation (English ↔ Malay, page by page; source
  detected by stop-word counts), question and find (only the most relevant pages, reported in
  `pages_used`), review (OCR-error suggestions per element; tables, pictures and formulas excluded),
  fields (values for missing and custom key-information fields) and, since Priority 2, compare (an
  explanation of the deterministic comparison with another document, §5.18).
- **Never silently truncated:** summary, translation and review refuse documents over
  `AI_MAX_DOCUMENT_CHARS` (`422 document_too_long`); longer texts are split, not cut.
- **Validation:** every reply must match the tool's schema; an invalid reply is asked for once more,
  then the task fails with `assistant_invalid_response`. Page numbers outside the document are
  dropped; citations, excerpts and evidence are `verified` only when found on that page; review
  suggestions only when the original text occurs in that element.
- **Prompt injection:** the document text is wrapped in the untrusted-document delimiters of
  `services/llm/prompt.py` (copies inside the text neutralised), the system prompt says it is data,
  and the task instruction comes last. Tested with the fake `injection` document; a small model can
  still be misled (README, Known limitations).
- **Nothing changes by itself:** results live in the task, never in the job. Accepting a review
  suggestion applies it through the normal corrections path (undoable); accepting a field suggestion
  writes a field correction (`ai` or `ai_inferred`). `POST .../suggestions/{id}` only records the
  decision.
- **Lifecycle:** tasks expire with their job, are deleted with it (job and batch DELETE, the
  sweeper's `take_expired`, which also removes tasks whose job is gone), and at startup `running`
  tasks are requeued; a task interrupted twice fails with `interrupted`. A `compare` task also
  belongs to its other document (`params.other`): it expires with the earlier of the two and is
  deleted with either (`delete_for_jobs` and `take_expired` match `params.other` too).
- **Frontend:** `components/ai/AiToolsPanel.tsx` (Summarise, Translate with Copy and Download .txt,
  Ask this document, Find information, Review OCR errors; results labelled AI-generated with the
  model name, delete, progress while queued/running polled every 2 s by `hooks/useAiTasks.ts`) and
  `ConsentDialog.tsx` before every run: what is sent, where (`model_location` from
  `/api/assistant/status`), that nothing goes to outside AI providers and nothing changes unless a
  suggestion is accepted; the box is never pre-ticked. When the assistant is disabled or unreachable
  the tools say so and are disabled.
- Logs: task and job ids, tool, counts, durations and codes; never text, questions, prompts or replies.

### 5.17 Password-protected PDFs (Priority 1)

The OCR service has no password parameter, so the platform unlocks the PDF itself
(`services/pdf_unlock.py`, pypdf with `cryptography` for AES):

```
browser: PDF.js says "needs a password" ─▶ PdfPasswordField ─▶ PDF.js checks it (preview opens)
   ─▶ POST /api/ocr/process ... pdf_password ─▶ file checks ─▶ unlock_if_needed ─▶ page count ─▶ queued
```

- Only PDFs that need a password are touched. Unencrypted PDFs and PDFs protected only against
  editing or printing (they open with an empty password) are left unchanged and never ask; a password
  sent with them is ignored.
- Missing password → `422 pdf_password_required`; wrong → `422 pdf_password_incorrect`. Otherwise the
  stored upload is replaced (same `stored_as`) by an **unlocked copy**, which the preview, retries,
  the OCR service and the exports use. Exports of it (e.g. the searchable PDF) are not
  password-protected.
- The password is used once in memory: never stored, logged, put in an error message or sent to the
  OCR service or the model (a backend test captures every log record to check). In the browser it lives
  only in the upload page's state (`utils/pdfPassword.ts`), is forgotten when the file changes and after
  each upload, and **Process** stays disabled until the PDF is unlocked. In a batch, a PDF refused for
  its password gets a per-file password field on the batch page and is sent again
  (`services/batchUploads.ts`).

### 5.18 Comparing two documents (Priority 2)

Full API: [API_INTEGRATION.md](API_INTEGRATION.md) §2 "`POST /api/ocr/compare`".

```
/compare?first=&second= (ComparePage) ─▶ POST /api/ocr/compare {first, second}
   ─▶ same id? 422 same_document ─▶ export rate limit ─▶ both owned (404) and done (409)
   ─▶ compare_jobs(first, second) in a worker thread ─▶ 200 Comparison (never stored)
"Explain the differences with AI" ─▶ ConsentDialog ─▶ POST /api/ocr/jobs/{first}/ai
   {tool: "compare", params: {other: second}} ─▶ AiWorker: compare_jobs again ─▶ compact_text
   (≤ AI_CHUNK_CHARS) ─▶ model ─▶ {overview, differences[≤ 15]} with page-checked citations
```

- **Code:** `services/compare.py` (pure functions, no I/O, nothing logged), `routes/compare.py` (thin
  route; reuses `admit_export_download`), `services/ai_tools/tools.py` `run_compare`,
  `prompts.compare_task` / `COMPARE_SCHEMA`, `results.compare_result`.
- **Text source:** each document's reviewed result (text corrections applied): one line per text
  line of Title, Section-header, Text and Caption elements, and one line per table row
  (`cell | cell`), each with its page and kind.
- **Diff:** `difflib.SequenceMatcher(autojunk=False)` over whitespace- and case-normalised lines.
  Replace blocks are paired in order with an 8-line look-ahead; pairs below 0.4 word similarity
  become removed + added. Changed pairs get word-level segments (`<ins>`/`<del>` in the page) and
  feed the number and date lists (dates through `fields.rules.find_dates`, the key-information
  detector, so normalisation is the same). Structure (pages, headings, counts of tables, pictures and
  formulas, table shapes) and differing key-information fields are added.
- **Bounded work:** 20,000 lines per side, 3,000 change entries, 1,000 numbers/dates, text clipped
  to 1,000 characters; `truncated` says when something was cut. A guard stops lines that are
  repeated very often in both documents from anchoring the match once the estimated work passes
  2,000,000 (`MAX_MATCH_WORK`, `FREQUENT = 50`); before it was added, the repeated-lines timing case
  took 7.8 s (PERFORMANCE.md, "Document comparison").
- **AI explanation:** the model gets the comparison, not the documents. Consent covers both
  documents' recognised text and the list of differences, and the dialog says so. Results are
  labelled AI-generated; page numbers outside either document are dropped.
- **Frontend:** `pages/ComparePage.tsx` (two selects of completed documents from `GET
  /api/ocr/jobs`, *Compare*; linked as *Compare documents* in the sidebar and as *Compare with…* on
  each completed document in My documents), `components/compare/CompareResults.tsx` (summary line,
  *Identical* message, tabs for Text changes ("Added"/"Removed"/"Changed" labels and `<ins>`/`<del>`
  so colour is never the only signal, equal runs collapsed as "N unchanged lines"), Numbers, Dates,
  Structure and Key information, and a *Comparison shortened* notice when `truncated`) and `CompareExplanation.tsx` (the AI task with the existing
  polling and display), helpers in `utils/compare.ts`.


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
- **Text that comes from the backend in English** (goal labels and descriptions,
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
                                                   └─ OllamaLlmClient  ──▶ Ollama /api/chat ──▶ gemma4:e4b
```

**Separation and modes.** `build_llm_client(settings)` mirrors `build_ocr_client`: disabled
(`LLM_ENABLED=false`) or live (Ollama). These settings are independent of the OCR settings. A failure
(server down, model missing, timeout, unreadable answer) becomes an `LlmError` with a stable code and
an HTTP error; there are **no canned or made-up replies**. `GET /api/assistant/status` checks Ollama's `/api/tags` for the configured model and returns
only safe fields (enabled, available, mode, provider, model name, reason code, limits).

**Why Ollama's native API.** It lets the adapter turn off the model's reasoning output (`think: false`;
both Gemma 4 and Qwen3 reason by default) and
check installed models, using the `httpx` dependency the OCR adapter already has. Another server type
would be a new class behind the same `LlmClient` protocol, selected by `LLM_PROVIDER`.

**Prompt layout** (`build_prompt`). Trusted and untrusted text are kept apart:

1. `system`: fixed instructions written in the backend (what the platform does, rules, the reply
   language). The browser cannot add to or replace it; only the validated language code is inserted.
2. Earlier turns: the last `LLM_MAX_HISTORY_MESSAGES`, each cut to `LLM_MAX_MESSAGE_CHARS`; roles
   are only `user`/`assistant`.
3. The final user turn: the document text (only with consent) between
   `<<<DOCUMENT_TEXT_UNTRUSTED>>>` and `<<<END_DOCUMENT_TEXT>>>`, labelled as OCR text and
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
- `pages/DocumentsPage.tsx`: My documents (§5.11), with *Compare with…* per completed document.
- `pages/ComparePage.tsx` and `components/compare/` (`CompareResults`, `CompareExplanation`):
  comparing two documents (§5.18).
- `hooks/`: `useBackendHealth` (polls `/api/health` every 15 s), `useOcrCapabilities` (loads
  `/api/ocr/options`, with retry), `useObjectUrl` (creates and revokes `blob:` URLs), `usePdfDocument`
  / `usePdfPage` (PDF.js), `useElementSize` (ResizeObserver), `useFileDrop` (flicker-free drag and drop).
- `lib/pdf.ts`: lazy PDF.js loader and worker set-up.
- `components/layout`: the app shell. The sidebar collapses to icons below the `md` breakpoint. History
  and Settings are visible but disabled and marked "Soon". `LanguageSwitch` (EN | BM) sits in the top bar.
- `components/assistant/AssistantPanel.tsx`: the AI assistant (§5.9).
- `i18n/`: language set-up and helpers (`i18n.ts`) and the `en`/`ms` dictionaries (§5.8).
- `components/upload`: `FileDropzone`, `SelectedFileCard` (Replace/Remove), `GoalPicker`,
  `ExpertOptionsPanel` (shown as "Advanced settings", only with expert mode), `FieldRequestEditor`
  (document type and own fields, §5.15), `PdfPasswordField` (§5.17), `PictureOptionsPanel`
  ("Additional options": extract / describe pictures, §3),
  `ProcessingStatus` (progress, cancel, error with retry, "processed" notice).
- `components/viewer`: `DocumentPreview`, `PreviewToolbar`, `PdfPageCanvas`, `BoundingBoxOverlay`;
  the result views `PageNavigator`, `PageResult`, `ElementBlock`, `TextView`, `TablesView`, `DataTable`,
  `WarningsList` (top summary), `ResultSummary`, `RawJsonPanel`; `ElementEditor` (inline correction),
  `ExportMenu` (downloads server-generated files, §5.7); `elementStyles.ts` (labels and colours per element type).
- `components/viewer/KeyInformationView.tsx`: the Key information view (§5.15).
- `components/exports/ZipExportPanel.tsx`: multi-document ZIP exports on the batch page and My documents (§5.14).
- `components/ai/`: `AiToolsPanel`, `AiToolResults`, `AiTaskParts` and `ConsentDialog` (§5.16);
  `components/common/Dialog.tsx` (labelled, focus-trapped dialog); `hooks/useAiTasks.ts` (polling).
- `utils/`: `fileValidation.ts` (client-side checks), `zoom.ts` (fit and zoom maths), `latexTable.ts`
  (simple LaTeX `tabular` → rows, padded; anything unusual is shown as source text), `formula.ts`
  (readable formulas), `bbox.ts` (box validation and CSS percentages), `resultPages.ts` (page lookup,
  per-page warnings, pages needing attention), `edits.ts` (correction keys, `applyEdits`, audit list),
  `exportOptions.ts` (which formats can be chosen and why not, the recommended one, goal card order,
  ZIP formats and progress text; it builds no files), `fields.ts` (which result views are offered,
  key-information helpers, form fields and checkboxes), `compare.ts` (comparison helpers and the
  compare URL), `aiTools.ts` (consent scope and AI result helpers), `pdfPassword.ts`
  (password codes and the PDF.js check), formatting helpers.
  Pure modules have Vitest tests next to them (`*.test.ts`); `src/test/fixtures.ts` holds small
  hand-built results for them (the frontend never imports the backend's test fixtures).

## 7. Key decisions

| Decision | Reason |
|---|---|
| Mirror the OCR service's result schema exactly and pass it through unchanged | The service is the source of truth; the platform should not invent or rename fields. Week 2 viewers can rely on the documented contract |
| Ignore unknown fields from the service | The contract grows additive-only (CONTRACT.md §8), so a newer service must not break us |
| Wrap results in an envelope (job id, goal, options, uploaded file) | The service's result stays untouched; the platform's own data sits beside it |
| No mock mode; a test-only fake OCR service and fake Ollama instead | Since 2026-12-11 the platform is connected to the real service. Sample data that can reach users is a risk; tests still need fixtures, so they live in `backend/tests/fakes/` and the real clients talk to them through their normal HTTP code |
| Clients choose a goal, not OCR settings | Non-technical users think in outcomes ("an editable document"), as in end-user tools such as Acrobat; feature switches belong in developer tools |
| `mode`/`engine` are not sent; the OCR service decides | The service already decides per page, and its operator tunes the default from measured accuracy |
| Advanced settings on in development, off elsewhere unless `EXPERT_MODE=true`; rejected by the API when off | Testers see the service's real options; clients never see OCR jargon by default (Day 2 changed the default from always-off) |
| The fake OCR service applies the picture options to its fixtures | So tests of "Just the text" never see picture descriptions the real service would not have produced |
| Form fields to the platform; query parameters to the service | Simple for the browser (one multipart form); exactly what the service expects |
| `GET /api/ocr/options` endpoint | The UI reads supported formats, size limit and limits from the backend instead of duplicating them |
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
| No Docker for the app, no Redis or job queue | Not needed for a prototype: one process, in-process background tasks. (In deployment PostgreSQL and Ollama run in their own containers; see [PRIVACY_AND_SECURITY.md](PRIVACY_AND_SECURITY.md)) |
| i18next for EN/BM, English default, only the language code stored | Standard, small API; plurals and interpolation built in; persistence of nothing but a preference |
| Backend text translated in the frontend by id/code | No API change; English stays exactly the backend's wording |
| Assistant behind the backend, Ollama native API, no tools | Model server and keys never reach the browser; `think: false` and model checks; nothing for the model to act on |
| Document text only with per-result consent, delimited as untrusted, question last | Privacy by default; best available defence for a small model against instructions inside documents |
| Plain-text rendering of replies | No HTML or Markdown injection surface and no new dependency |
| Corrections stored as a separate `edits` map, not by editing the result | The original OCR output stays intact for "Show original", undo and the JSON audit trail; clearing one map resets everything |
| All exports generated on the server (Priority 0; replaced the Day 5 browser exports) | Mature Python libraries for Word, Excel and PDF; the server already has the original upload (TIFF included), the crops and the saved corrections; long documents and batch ZIPs no longer load the browser. CPU work runs in worker threads with concurrency caps, never on the event loop (§5.7, §5.14) |
| Batch ZIPs built in the background on disk, progress as document counts | A many-document ZIP can take a while; a queued job survives a refresh and a restart, streaming to disk keeps memory flat, and counts are real progress (no guessed percentage) |
| An export expires with the earliest of its documents and is deleted with any of them | A ZIP never outlives the 24 h promise for the documents inside it |
| Technical details only with expert mode | Raw JSON is a developer tool; clients see only the readable views. The deployed server sets `EXPERT_MODE=false`, which also hides Advanced settings |
| Key information by deterministic rules, not a model | Values must come from the document with page and evidence, and must never be invented; rules are fast, testable and need no consent. A model only *suggests* missing values, behind consent, and the user decides |
| Key information, field corrections and AI results stored beside the OCR result, never inside it | The original OCR output stays intact; each layer can be reset or deleted on its own |
| AI tools as background tasks with validated JSON and page-checked citations | Long documents need several model requests; schemas plus one retry make bad replies fail clearly (`assistant_invalid_response`) instead of showing invented structure; "verified" tells the user which quotes are really on the page |
| Explicit consent per AI run, checked by the server | The browser cannot send document text to the model by default or by accident; the checkbox is never pre-ticked. Since 18 Dec 2026 the user may choose "Don't ask me again in this browser" (stored as one localStorage flag, undone on the Privacy page); the server check is unchanged |
| Unlock password-protected PDFs on the platform and keep the unlocked copy | The OCR service has no password option; keeping the unlocked copy means the password is needed once and never stored |
| Picture options as plain upload fields that can only turn options on (Priority 2) | Clients can ask for picture images or descriptions without Advanced settings; turning options off stays an expert override, so a client can never make a goal produce less than it promises |
| Checkboxes read from glyphs in the text, with the limit stated everywhere (Priority 2) | The OCR contract has no checkbox element; the live model writes most boxes as glyphs, but not all (one tick came back as a picture), so the UI and every export say a tick may be missing, and users can correct ticks |
| Comparison computed on demand, deterministic, never stored (Priority 2) | Nothing new to retain or delete; the user's corrections are always included; an AI explanation is optional, behind consent, and reads only the list of differences |
| A compare AI task belongs to both documents (Priority 2) | It holds text from both, so it expires with the earlier one and is deleted with either |
| OCR LaTeX passed into the `.tex` and MathML only through allow-lists (Priority 2) | Formula and table LaTeX is untrusted document content; `\input`, `\write18` or a MathML `href` must never reach the file |

## 8. Designed for later (not built yet)

| Future feature | Where it plugs in |
|---|---|
| Async jobs (`202` + `GET /ocr/jobs/{id}`) | **Built (§5.10)**; tested against the fake service, no recorded end-to-end check against the real service yet. Later: webhook instead of polling, results now persist across backend restarts (§5.11) |
| Bounding boxes on the preview | **Built** (read-only, §5.6). Later: drag-to-edit together with manual correction |
| Picture crops | **Built (§5.10)**: proxy route, review page images, Word embedding |
| Batch | **Built (§5.13)** as platform batches of single `/ocr` calls with a queue. Later: the service's `/ocr_batch` if it proves faster; a shared queue (e.g. Postgres or Redis) for several backend processes |
| Export | **Built on the server (§5.7, §5.14):** Word, searchable PDF (PDF and all image formats, TIFF included), Excel, TXT, Markdown, CSV, JSON, HTML (formulas as MathML since Priority 2), LaTeX, the AI knowledge base (.jsonl) and the pictures ZIP, plus background ZIPs of several documents. Tested against the fake OCR service and unit fixtures only. Later: a font for CJK, Arabic and Tamil in the PDF; word-level boxes for exact PDF selection (needs the service); JPEG EXIF orientation |
| Extract key information | **Built (Priority 1, §5.15)** with deterministic rules and optional AI suggestions; tested against fake OCR results and unit fixtures only. Later: measured accuracy on real documents, more categories and synonyms |
| AI document tools | **Built (Priority 1, §5.16)**; tested against the fake model server only. Later: measured quality with the deployed model, more target languages |
| Forms, checkboxes | **Partly built (Priority 2, §5.15)** by platform rules: form fields from labelled lines, checkboxes only from glyphs in the text. Later: detection beyond glyphs once the OCR contract has a checkbox element |
| Language selection | Only once the OCR service supports it; then as a new goal or option in `processing_policy` |
| Document comparison | **Built (Priority 2, §5.18)**, with an optional AI explanation; tested against the fakes only |
| PDF/A, Word equations (OMML) | **Deferred.** PDF/A needs validation before the label may be used, and the validator (veraPDF) needs Java, which is not on the server. OMML formulas in Word are not built |
| Manual correction | **Text correction built (Day 5, §5.7).** Later: move/resize regions, change an element's type, add or delete elements, add table rows/columns. Corrections are now saved with the document (§5.11) |
| History | **My documents built (§5.11)**, 24 h, per account (§5.12). Later: shared database and object storage for several backend processes |
