# Architecture

## 1. The big picture

```
┌──────────────┐   HTTP/JSON    ┌──────────────────────────────┐   HTTP (later)   ┌──────────────────┐
│ React app    │ ─────────────▶ │ Platform backend (FastAPI)   │ ───────────────▶ │ OCR service      │
│ (browser)    │  /api/...      │                              │  POST /ocr       │ (ocr-service-main│
│              │ ◀───────────── │  routes → services → client  │ ◀─────────────── │  on the GPU host)│
└──────────────┘                └──────────────┬───────────────┘                  └──────────────────┘
                                               │ (now)
                                               ▼
                                     mocks/fixtures/*.json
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
routes/ocr.py ──▶ document_processing.process_document ──▶ processing_policy.resolve_options (goal → options)
                                                       └──▶ OcrClient (interface, services/ocr_client.py)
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
- **Ready for Week 2.** `renderOverlay(page)` receives the page index and its displayed size in CSS
  pixels. OCR bounding boxes are 0..1 fractions of the page, so an overlay only multiplies them by that
  size. Nothing uses the slot yet.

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
   It checks the response shape (including `status: "completed"`) before trusting it.
3. The backend validates the **options first** (enums → `422 invalid_request`; advanced fields while
   disabled → `422 expert_options_disabled`; `mock_scenario` while scenarios are unavailable →
   `422 mock_scenario_unavailable`), so nothing invalid reaches the OCR client and the upload is not
   read for a request that will fail anyway. Then `file_service.validate_upload`:
   extension → declared MIME type (generic types such as `application/octet-stream` are fine; a
   *different specific* type is not) → size (from the declared size if known, otherwise while reading
   in 1 MB chunks) → non-empty → magic bytes → cheap structure checks (PNG `IHDR`, BMP header size,
   WebP chunk, a PDF object, ...). The filename is reduced to a safe base name.
4. `processing_policy` turns the goal plus any advanced overrides into `ServiceOptions`.
5. Mock: waits `OCR_MOCK_DELAY_SECONDS`, loads and validates the chosen fixture, applies the picture
   options. Live: `POST {OCR_SERVICE_URL}/ocr` with the original bytes, the canonical MIME type for the
   detected format, and the options as query parameters.
6. `document_processing` wraps the result in the response envelope (`source`, `simulated`, ...).
7. The frontend stores the result in the session and opens the review page.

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

Refresh: everything is in memory, so a refresh starts a new session (the review page says so). A
browser warning appears if the user tries to leave while a request is running. Documents and results
are never stored in `localStorage`.

**Future job IDs:** an async OCR job would add a `jobId` to the session and `queued`/`running`
statuses between `processing` and `completed`; the reducer is where that transition goes. The
response already carries `status: "completed"`, and `ProcessingJobResponse` (`types/ocr.ts`) is the
agreed shape of the future `202` reply, so the frontend can tell the two apart.

## 6. Frontend structure

- `services/api.ts`: the only code that calls `fetch`. Converts network failures, timeouts, error
  bodies and malformed responses into an `ApiError` with a human-readable message.
- `types/ocr.ts`: TypeScript mirror of the backend schemas.
- `context/`: the in-memory session (§5.5).
- `hooks/`: `useBackendHealth` (polls `/api/health` every 15 s), `useOcrCapabilities` (loads
  `/api/ocr/options`, with retry), `useObjectUrl` (creates and revokes `blob:` URLs), `usePdfDocument`
  / `usePdfPage` (PDF.js), `useElementSize` (ResizeObserver), `useFileDrop` (flicker-free drag and drop).
- `lib/pdf.ts`: lazy PDF.js loader and worker set-up.
- `components/layout`: the app shell. The sidebar collapses to icons below the `md` breakpoint. History
  and Settings are visible but disabled and marked "Soon".
- `components/upload`: `FileDropzone`, `SelectedFileCard` (Replace/Remove), `GoalPicker`,
  `ExpertOptionsPanel` (shown as "Advanced settings"), `MockScenarioSelect` (development only),
  `ProcessingStatus` (progress, cancel, error with retry, "processed" notice).
- `components/viewer`: `DocumentPreview`, `PreviewToolbar`, `PdfPageCanvas`; the result views
  `PageResult`, `ElementBlock`, `TextView`, `TablesView`, `DataTable`, `WarningsList`, `ResultSummary`.
- `utils/`: `fileValidation.ts` (client-side checks), `zoom.ts` (fit and zoom maths), `latexTable.ts`
  (simple LaTeX `tabular` → rows; anything unusual is shown as source text), formatting helpers.
  Pure modules have Vitest tests next to them (`*.test.ts`).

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
| Uploads processed in memory, never saved by us | Nothing to clean up, nothing sensitive left on disk. (FastAPI's multipart parser may spool large uploads to a temporary file, which it deletes after the request) |
| Magic-byte sniffing and cheap structure checks, no imaging/PDF libraries | Catches renamed, truncated and fake files cheaply; full decoding is the OCR service's job |
| Lenient MIME check | Browsers often send `application/octet-stream` or nothing for BMP/TIFF/WebP; only a contradicting type is rejected. The backend forwards the canonical type for the detected content |
| PDF.js (`pdfjs-dist`) directly, not React-PDF | One dependency instead of two; full control over rendering one page at a time; the worker is bundled locally |
| Preview never blocks processing | Browser decoders differ from the OCR service's (e.g. TIFF); the backend and service have the final word |
| Session in React Context + `useReducer`, no Redux/Zustand | One page-level session with a handful of fields; a reducer makes the transitions explicit and testable |
| Indeterminate progress only | No real progress signal exists; a fake percentage would mislead |
| Vitest for pure logic only, no DOM testing library | Covers validation, zoom, the session reducer and response checks cheaply; UI flows are verified in a real browser |
| `create_app(settings, ocr_client)` factory | Tests build isolated apps with their own settings, without reading a real `.env` |
| Per-request `httpx.AsyncClient` in the live client | Simplest correct option for a prototype; can be moved to a shared client in the app lifespan if needed |
| oxlint instead of ESLint | The Vite template now ships TypeScript 7, which `typescript-eslint` does not support yet (peer range `<6.1`). oxlint is the template's default and enforces the same React-hooks rules |
| No database, Docker, Redis or job queue | Not needed for a single-user prototype |

## 8. Designed for later (not built yet)

| Future feature | Where it plugs in |
|---|---|
| Async jobs (`202` + `GET /ocr/jobs/{id}`) | **Interfaces defined (Day 3), nothing implemented.** Backend: `AsyncOcrClient` protocol (`submit`, `get_job`) and `OcrJob` in `services/ocr_client.py`; `JobAccepted`/`SingleJobStatus` mirror the service in `schemas/ocr_service.py`; `ProcessingJobResponse` (`status: queued/running`, `job_id`, `poll_url`) in `schemas/platform.py`. `LiveOcrClient._interpret` already returns the parsed `JobAccepted` for a `202`; `process` turns it into `501 async_job_not_supported` for now. To build: a mock "long document" client, `document_processing.submit_document`/`get_job_status`, route `GET /api/ocr/jobs/{id}`, and `queued`/`running` statuses in the session reducer |
| Bounding boxes on the preview | `DocumentPreview`'s `renderOverlay(page)` slot: multiply each 0..1 bbox by the page's displayed width/height |
| Picture crops | Backend proxy route for `/media/{job_id}/{file}` (keeps the API key server-side) |
| Batch | `POST /api/ocr/batch` → service `/ocr_batch` |
| Export (DOCX, TXT, XLSX/CSV, Markdown, JSON) | New `services/export_service.py` working on `OcrResult`; each goal already lists its export formats (`GoalInfo.export_formats`, default first) |
| Forms, checkboxes, language selection | Only once the OCR service supports them; then as new goals or options in `processing_policy` |
| Manual correction | Frontend state on top of `OcrResult`; export uses the edited copy |
| History | Optional SQLite store; currently in-memory only |
