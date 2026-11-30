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

## 3. The OCR integration layer (mock vs live)

```
routes/ocr.py ──▶ OcrClient (interface, services/ocr_client.py)
                     ├── MockOcrClient  (services/mock_ocr.py)  OCR_MOCK_MODE=true   (default)
                     └── LiveOcrClient  (services/live_ocr.py)  OCR_MOCK_MODE=false
```

- `build_ocr_client(settings)` picks the implementation **once, at startup**. The route receives
  "an OCR client" and does not know which one it is. This is the *adapter pattern*.
- Both return the same `ProcessDocumentResponse`, so the frontend needs no changes to go live.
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
  "uploaded_file": { "filename": "my-scan.pdf", "detected_format": "pdf", ... },
  "options": { "mode": "auto", ... },
  "result": { ...exactly the OCR service's result shape... }
}
```

The fixture also keeps its own `document_name` (e.g. `sample-table.png`) instead of being renamed to
the upload, and the UI shows an amber "Simulated result" banner plus a "Mock mode" header badge.

## 4. Request flow: processing a document

1. The user selects a file. The frontend checks the extension and size immediately (for fast
   feedback) and previews it locally with a temporary `blob:` URL. Nothing is uploaded yet.
2. **Process document** sends `POST /api/ocr/process` as `multipart/form-data`: the file plus
   `mode`, `engine`, `describe_pictures`, `include_crops` and (mock mode only) `mock_scenario`.
3. FastAPI validates the form fields against the enums (bad values → `422 invalid_request`).
4. `file_service.validate_upload` re-checks everything on the server: allowed extension, size read in
   chunks (stops early at the limit → `413`), non-empty, and **magic bytes** (the first bytes of the
   file must really be a PDF/PNG/JPEG/... matching the extension → otherwise `422 file_content_mismatch`).
   The filename is reduced to a safe base name.
5. The route hands the validated document to the OCR client.
6. Mock: waits briefly, loads and validates the chosen fixture, wraps it in the envelope.
   Live: sends `POST {OCR_SERVICE_URL}/ocr` with the file and options as query parameters, then validates the reply.
7. The frontend stores the file and response in memory (React context) and navigates to the review page.

Errors from any step use one JSON shape:
`{"error": {"code": "...", "message": "...", "simulated": false}}`.

## 5. Frontend structure

- `services/api.ts`: the only code that calls `fetch`. Converts network failures and error bodies into
  an `ApiError` with a human-readable message.
- `types/ocr.ts`: TypeScript mirror of the backend schemas.
- `context/`: holds the current file and result in memory. Reloading the page clears it; persistence
  (history) is a later, optional feature.
- `hooks/`: `useBackendHealth` (polls `/api/health` every 15 s for the header indicator),
  `useOcrCapabilities` (loads `/api/ocr/options`: formats, limit, options, mock scenarios),
  `useObjectUrl` (creates and revokes preview URLs).
- `components/layout`: the app shell (sidebar, header, workspace). History and Settings are visible
  but disabled and marked "Soon", so unfinished features never look functional.
- `components/upload`, `components/viewer`: presentational pieces used by the two pages.

## 6. Key decisions

| Decision | Reason |
|---|---|
| Mirror the OCR service's result schema exactly and pass it through unchanged | The service is the source of truth; the platform should not invent or rename fields. Week 2 viewers can rely on the documented contract |
| Ignore unknown fields from the service | The contract grows additive-only (CONTRACT.md §8), so a newer service must not break us |
| Wrap results in an envelope with `source`/`simulated` | Makes it impossible to confuse simulated and real results |
| Options sent to the platform as form fields; forwarded to the service as query parameters | Simple for the browser (one multipart form); exactly what the service expects |
| `GET /api/ocr/options` endpoint | The UI reads supported formats, size limit and mock scenarios from the backend instead of duplicating them |
| Uploads processed in memory, never saved by us | Nothing to clean up, nothing sensitive left on disk. (FastAPI's multipart parser may spool large uploads to a temporary file, which it deletes after the request) |
| Magic-byte sniffing without extra libraries | Catches renamed files cheaply; full decoding is the OCR service's job |
| `create_app(settings, ocr_client)` factory | Tests build isolated apps with their own settings, without reading a real `.env` |
| Per-request `httpx.AsyncClient` in the live client | Simplest correct option for a prototype; can be moved to a shared client in the app lifespan if needed |
| oxlint instead of ESLint | The Vite template now ships TypeScript 7, which `typescript-eslint` does not support yet (peer range `<6.1`). oxlint is the template's default and enforces the same React-hooks rules |
| No database, Docker, Redis or job queue | Not needed for a single-user prototype |

## 7. Designed for later (not built yet)

| Future feature | Where it plugs in |
|---|---|
| Async jobs (`202` + `GET /ocr/jobs/{id}`) | New `OcrClient.get_job()`; new route `GET /api/ocr/jobs/{id}`; `LiveOcrClient` currently reports `501 async_job_not_supported` |
| Picture crops | Backend proxy route for `/media/{job_id}/{file}` (keeps the API key server-side) |
| Batch | `POST /api/ocr/batch` → service `/ocr_batch` |
| Export (JSON, Markdown/TXT, DOCX, CSV) | New `services/export_service.py` working on `OcrResult` |
| Manual correction | Frontend state on top of `OcrResult`; export uses the edited copy |
| History | Optional SQLite store; currently in-memory only |
