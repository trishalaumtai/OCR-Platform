# API integration

This document covers (1) the existing OCR service's API as verified from its source, (2) the platform's
own API, and (3) what remains to connect the two.

**Verified against:** `ocr-service-main` as provided on 2026-11-30: `README.md`, `docs/CONTRACT.md`
(contract **v2.3**, 2026-11-24), `app/main.py`, `app/schemas.py`, `app/config.py`, `app/documents.py`,
`app/pipeline.py`, `app/jobs.py`, `app/tests/test_api.py`, `config/ocr.env.example`.
The service has **not** been called over the network; everything below comes from reading its code.

---

## 1. Existing OCR service (verified)

### 1.1 Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/health` | open | `{"status": "ok"\|"degraded", "models", "device": "remote", "backend": "nim-http", "upstreams", "jobs", "parser", "parser_version"}` |
| `GET` | `/v1/models` | Bearer | OpenAI-style model list with a `role` per model |
| `POST` | `/ocr` | Bearer | One document → result (`200`) or job handle (`202`) |
| `POST` | `/ocr_batch` | Bearer | 2–100 documents → job handle (`202`), always async |
| `GET` | `/ocr/jobs/{job_id}` | Bearer | Job status; result inline when done; per-document status for batches |
| `GET` | `/media/{job_id}/{filename}` | Bearer | Picture crops (`picture_N.png`) when `include_crops=true` |

### 1.2 Authentication

`Authorization: Bearer <key>` on everything except `/health`. Keys come from the service's own
`OCR_SERVICE_API_KEY` (comma-separated list). **Empty means open access**, which the service README
says is acceptable only on the private tailnet. Wrong or missing token → `401`.

### 1.3 `POST /ocr` request

- Multipart field **`document`**, exactly one file.
- Accepted extensions (checked by extension in `documents.check_supported`): `.pdf .jpg .jpeg .png .bmp .tif .tiff .webp`.
- Options are **query parameters** (not form fields):

| Param | Type | Default | Values / meaning |
|---|---|---|---|
| `mode` | enum | service's `OCR_DEFAULT_MODE` (`auto`) | `auto`, `force_ocr`, `text_layer` |
| `engine` | enum | `auto` | `auto`, `nemotron-parse`, `nemoretriever-ocr` |
| `describe_pictures` | bool | `true` | VLM caption per Picture |
| `include_crops` | bool | `false` | Save crops and set `image_url` |
| `async` | bool | `false` | Always return a job handle |
| `webhook_url` | string | — | POSTed the job status on `done`/`error` |

PDFs with more than `OCR_SYNC_MAX_PAGES` (default **10**) pages are processed asynchronously even
with `async=false`.

### 1.4 Responses

**`200` OcrResult** (`app/schemas.py`):

| Field | Type | Notes |
|---|---|---|
| `document_name` | string | Uploaded filename |
| `page_count` | int | |
| `mode_used` | `auto`\|`force_ocr`\|`text_layer` | |
| `job_id` | string | Also used in crop URLs |
| `pages` | Page[] | |
| `parser` | string \| null | v2.3: configured parse model name |
| `parser_version` | string \| null | v2.3: checkpoint stamp; null until a page is parsed |
| `warnings` | string[] | Best-effort degradations, e.g. `page 1: 1 picture caption(s) failed` |

Page: `page_number` (**zero-based** int), `text_layer_available` (bool), `trimmed` (PageTrim \| null),
`quality` (`ok` \| `review` \| `empty`), `elements` (Element[]).

PageTrim (v2): `rule` (e.g. `R2`, `LIMIT`), `mode` (`cut` \| `collapsed`), `runs` (int), `element_index` (int \| null).

Element:

| Field | Type | Notes |
|---|---|---|
| `type` | enum | `Title`, `Section-header`, `Text`, `Caption`, `Table`, `Picture`, `Formula` |
| `text` | string | Plain text; `\begin{tabular}...` for Table; `\( ... \)` LaTeX for Formula |
| `bbox` | `{xmin, ymin, xmax, ymax}` floats | Normalised 0–1 against the page image, top-left origin |
| `description` | string | VLM caption for Picture; `""` otherwise or on caption failure |
| `confidence` | float \| null | **Only** from `nemoretriever-ocr`; null for nemotron-parse and text layer |
| `image_url` | string \| null | `/media/{job_id}/picture_N.png` with `include_crops=true` |
| `ocr_source` | enum | `nemotron-parse`, `nemoretriever-ocr`, `text_layer` |
| `raw_type` | string \| null | Original engine class when remapped (e.g. `List-item`, `Page-footer`) |
| `truncated` | bool | v2: the degeneracy guard acted inside this element |

Quality rules (`pipeline._page_quality`): `empty` = no text and no Picture; `review` = trimmed page or
fallback engine used; otherwise `ok`. In `text_layer` mode, `review` means fragmented or reordered text.

**Reading order** has no dedicated field: it is the order of `elements` (engine order on the
nemotron-parse path; top-to-bottom, left-to-right on the fallback and text-layer paths).

**`202` JobAccepted:** `{"job_id", "status": "queued", "result_url": "/ocr/jobs/{id}", "document_count"?}`.

Job status: `{"job_id", "kind": "single"|"batch", "status": "queued"|"running"|"done"|"error",
"created_at", "updated_at", "result"?, "error"?}`; batch jobs add `document_count` and `documents[]`.
Jobs live in memory and expire after `OCR_JOB_TTL_SECONDS` (3600); a service restart loses them (`404`).

### 1.5 Errors

Body is FastAPI's default `{"detail": "<message>"}`.

| Status | When |
|---|---|
| `401` | Bad or missing Bearer token |
| `413` | File over `OCR_MAX_UPLOAD_MB` (100) or request over `OCR_MAX_REQUEST_MB` |
| `422` | Unsupported type, empty or undecodable file, bad parameter, batch size outside 2..100 |
| `502` | nemotron-parse and fallback both failed, or a pinned engine failed |
| `504` | A sync request hit `OCR_JOB_TIMEOUT_SECONDS` |

A failed picture caption never fails the request: `description` is `""` and a warning is added.

### 1.6 Corrections to the earlier (pre-review) assumptions

| Earlier assumption | Verified reality |
|---|---|
| Options are "processing options" in general | They are **query parameters** on `/ocr` |
| "Picture crop extraction" as a separate feature | Only the `include_crops` flag plus the `/media` endpoint |
| "Reading order information" | No field; implied by `elements` order |
| Confidence scores generally available | Only for `nemoretriever-ocr` elements |
| Page numbers | Zero-based |
| — (not in the brief) | Contract v2 fields `trimmed`/`truncated`, v2.3 fields `parser`/`parser_version` |

---

## 2. Platform API (this backend)

Base URL: `http://localhost:8000/api`. Interactive docs: `http://localhost:8000/docs`.

**Sign-in.** Every endpoint except `GET /api/health` and `GET /api/ocr/options` needs a signed-in
session (cookie `ocr_session`: HttpOnly, SameSite=Lax, path `/api`, Secure outside development).
Every stored job belongs to the signed-in account, and every job endpoint below only sees the
caller's own jobs (others answer `404`). Browsers must send the cookie
(`fetch(..., { credentials: 'include' })`); CORS allows credentials for the origins in
`CORS_ORIGINS`. POST/PUT/DELETE from any other `Origin` get `403 origin_not_allowed`. Limits,
settings and policies: [ACCESS_CONTROL.md](ACCESS_CONTROL.md); storage: [DATABASE.md](DATABASE.md).

Errors may now carry `details` (machine-readable numbers for the UI) and, for `429`, a `Retry-After`
header: `{"error": {"code", "message", "details"?}}`.

| Status | `code` | Where | Cause |
|---|---|---|---|
| 401 | `auth_required` | every protected route | No valid session (never signed in, signed out, expired) |
| 401 | `login_failed` | `POST /api/auth/login` | Wrong username or password (same answer for both) |
| 403 | `account_disabled` | every protected route | The account was disabled by an administrator |
| 403 | `origin_not_allowed` | POST/PUT/DELETE | Sent by a page on another site |
| 429 | `login_rate_limited` | `POST /api/auth/login` | Too many attempts from this IP or for this username |
| 429 | `ip_rate_limited` / `user_rate_limited` | `POST /api/ocr/process` | Too many documents in the last minute (`details.limit`, `window_seconds`) |
| 429 | `daily_page_quota_exceeded` | `POST /api/ocr/process` | `details`: `limit`, `used`, `requested`, `remaining`, `resets_at` (next 00:00 UTC) |
| 429 | `queue_full` | `POST /api/ocr/process`, retry | `MAX_QUEUED_JOBS_PER_USER` documents already waiting or running (`details`: `limit`, `open`); `Retry-After: 30` |
| 429 | `too_many_uploads` | `POST /api/ocr/process` | More than `MAX_CONCURRENT_UPLOADS` uploads in flight from one session (`details.limit`); `Retry-After: 2`. Sent by middleware before the body is read |
| 413 | `file_too_large` | `POST /api/ocr/process` | `Content-Length` already over the limit: refused by middleware before the body is read |
| 422 | `too_many_pages` | `POST /api/ocr/process` | Over `MAX_PAGES_PER_DOCUMENT` (`details`: `limit`, `pages`) |
| 422 | `image_too_large` | `POST /api/ocr/process` | Over `MAX_IMAGE_MEGAPIXELS`, including decompression bombs (`details`: `limit_megapixels`, `megapixels` or null) |
| 422 | `batch_limit_exceeded` | batch create, `POST /api/ocr/process` with `batch_id` | `details`: `limit`, `unit` (`documents`/`MB`/`pages`), `current`, `kind` (`batch_files`/`batch_size`/`batch_pages`) |
| 429 | `assistant_rate_limited` | `POST /api/assistant/chat` | Too many assistant messages in the last minute |
| 422 | `page_count_unknown` | `POST /api/ocr/process` | The server could not count the pages (damaged/encrypted PDF, TIFF without images, over 10,000 pages) |
| 422 | `goal_unavailable` | `POST /api/ocr/process`, `POST /api/ocr/batches` | A goal that is listed but not available yet (none at the moment); `details`: `goal`, `reason` |
| 429 | `rate_limited` | `GET /api/ocr/jobs/{id}/export` (also `POST /api/ocr/compare`, which shares the budget) | More than `EXPORT_RATE_LIMIT_PER_MINUTE` single downloads in the last minute (`details`: `limit`, `window_seconds`) |
| 429 | `export_limit` | `POST /api/ocr/exports` | `EXPORT_MAX_ACTIVE_PER_USER` ZIP exports already queued or running (`details`: `limit`, `active`); `Retry-After: 10` |
| 422 | `export_unavailable` | `GET /api/ocr/jobs/{id}/export` | This document cannot be exported in this format; `details`: `format`, `reason` (see "Exports" below) |
| 422 | `invalid_export_format` | export routes | Unknown format (`details.allowed`) |
| 422 | `export_too_many_documents` / `export_empty` | `POST /api/ocr/exports` | More than `EXPORT_MAX_DOCUMENTS` documents (`details`: `limit`, `requested`) / no documents (e.g. an empty batch) |
| 404 | `export_not_found` | `/api/ocr/exports/{id}...` | Unknown, expired, deleted or someone else's export (or its file is gone) |
| 409 | `export_not_ready` | `GET /api/ocr/exports/{id}/download` | Still queued or running, or it failed (`details.status`) |
| 409 | `job_not_done` | `POST /api/ocr/jobs/{id}/fields/extract` (and exports, `POST /api/ocr/compare`, the `compare` AI tool) | The document (for a comparison: either document) has not finished processing |
| 409 | `fields_not_extracted` | `PUT /api/ocr/jobs/{id}/fields/corrections` | No key information was extracted from this document yet (run `fields/extract` first) |
| 429 | `rate_limited` | `POST /api/ocr/jobs/{id}/fields/extract` | Shares the `EXPORT_RATE_LIMIT_PER_MINUTE` budget with single downloads |
| 422 | `pdf_password_required` | `POST /api/ocr/process` | The PDF needs a password to open and none was sent (`pdf_password`) |
| 422 | `pdf_password_incorrect` | `POST /api/ocr/process` | The `pdf_password` sent does not open the PDF |
| 422 | `consent_required` | `POST /api/ocr/jobs/{id}/ai` | `consent` was not literally `true` (checked before anything else) |
| 422 | `document_too_long` | `POST /api/ocr/jobs/{id}/ai` | Summary, translation or review of a document over `AI_MAX_DOCUMENT_CHARS` (`details`: `limit`, `chars`); the text is never cut silently |
| 429 | `ai_limit` | `POST /api/ocr/jobs/{id}/ai` | `AI_MAX_ACTIVE_PER_USER` AI tasks already queued or running (`details`: `limit`, `active`); `Retry-After: 10` |
| 409 | `fields_not_extracted` | `POST /api/ocr/jobs/{id}/ai` (`fields` tool) | No key information to complete |
| 404 | `ai_task_not_found` | `/api/ocr/jobs/{id}/ai/{task_id}...` | Unknown, deleted or expired AI task, someone else's, or an unknown suggestion id |
| 503 | `assistant_disabled` | `POST /api/ocr/jobs/{id}/ai` | `LLM_ENABLED=false` |
| 422 | `same_document` | `POST /api/ocr/compare`, `POST /api/ocr/jobs/{id}/ai` (`compare` tool) | The same document was given twice (`first` = `second`, or `params.other` = the job itself) |

Every `429` has `details.retry_after_seconds` equal to `Retry-After`. CORS exposes `Retry-After` and
`Content-Disposition` to the allowed origins, so the page can read them (export file names).

### `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`

Login takes JSON `{"username", "password"}` and answers `{"username", "session_expires_at"}` with the
cookie. Logout answers `204` and deletes the session. `me` answers `{"username"}` or `401`. There is no
sign-up endpoint: accounts are created on the server (`python -m scripts.users create NAME`).

### `GET /api/account/usage`

`{"daily_page_limit", "pages_used", "pages_remaining", "resets_at", "active_jobs", "active_job_limit"}`
(plus `queued_jobs`) for the signed-in user. Pages are counted by the server; deleting a document never gives them back.

### `GET /api/health`

```json
{"status": "ok", "service": "OCR Platform", "version": "0.1.0", "environment": "development",
 "live_service_configured": true, "live_service_auth_configured": true, "ocr_service": "ready"}
```

Never includes the service URL or key, only whether they are set. `ocr_service` is what the OCR
service's own `GET /health` says (no key needed): `ready`, `degraded` or `unreachable`, or
`not_configured` when `OCR_SERVICE_URL` is empty. The probe is cached for a few seconds so a polling
page cannot flood the service. The header shows **OCR service unavailable** (or **partly
unavailable** for `degraded`) whenever it is not `ready`.

### `GET /api/ocr/options`

Supported extensions, `max_upload_mb`, the `goals` in upload-page order (id, label, description,
`result_view`, `export_formats` (recommended first), the goal's `describe_pictures`/`include_crops`,
`picture_options` (whether the upload form offers *Extract pictures and figures* / *Describe pictures
in words*: true for every goal except `searchable_pdf`), `available` and `unavailable_reason`) and `default_goal`, `expert_mode`,
the allowed `modes` and `engines` (empty unless Advanced settings are enabled), `processing_timeout_seconds` (the backend's
`OCR_REQUEST_TIMEOUT`; the browser waits this plus 30 s) and `retention_hours` (`RETENTION_HOURS`,
shown in the privacy notice), and the limits `max_pages_per_document`, `max_image_megapixels`,
`max_files_per_batch`, `max_batch_size_mb`, `max_batch_pages`, `max_concurrent_uploads` and
`max_job_attempts`. Used to build the upload form and the batch builder.

Every `/api` answer carries `Cache-Control: no-store` (the original file and picture crops:
`private, no-store`): results, corrections, chat and usage are never cached by browsers or proxies.

### `POST /api/ocr/process`

`multipart/form-data`:

| Field | Default | Notes |
|---|---|---|
| `document` | required | One file, same formats as the service |
| `goal` | `editable_copy` | `editable_copy`, `text_only`, `searchable_pdf`, `tables`, `key_information` (see "Key information" below), `accessible`. The platform turns the goal into service options (table below) |
| `batch_id` | — | Adds the document to a batch made with `POST /api/ocr/batches`. The batch's goal is used; the batch limits are checked in the same transaction |
| `field_category`, `custom_field` (repeated) | `general`, none | `key_information` only: see "Key information" below |
| `pdf_password` | — | Only for a PDF that needs a password to open (≤ 1024 characters). The backend unlocks it in memory (`services/pdf_unlock.py`), then stores and sends the **unlocked copy**; the password is never stored, logged or sent to the OCR service or the model. Ignored for files that are not encrypted or are protected only against editing (they open with an empty password). Missing → `422 pdf_password_required`; wrong → `422 pdf_password_incorrect` (the password is never echoed). The OCR service has no password parameter |
| `extract_pictures` | — | Picture option (Priority 2). `true` turns `include_crops` on, so each picture's image is saved for the exports. Not an Advanced setting: accepted with `EXPERT_MODE=false`. Can only turn the option on (`false` or unset leaves the goal's choice). Ignored by `searchable_pdf` and, with `batch_id`, replaced by the batch's choice |
| `describe_pictures` | — | `true`: picture option, turns `describe_pictures` on (a written description of each picture, about 2 s per picture); same rules as `extract_pictures`. `false` is still an **Advanced setting** (it turns the goal's descriptions off) |
| `mode`, `engine`, `include_crops`, `describe_pictures=false` | — | **Advanced settings.** Accepted when enabled (`APP_ENV=development` by default, or `EXPERT_MODE=true`); otherwise `422 expert_options_disabled`. Override the goal's choice (the picture options above are applied after them). Values exactly as the service's: `mode` ∈ `auto`, `force_ocr`, `text_layer`; `engine` ∈ `auto`, `nemotron-parse`, `nemoretriever-ocr` |

Optional header `Idempotency-Key` (8–100 of `A–Z a–z 0–9 _ -`): a repeat from the same user with
the same key returns the existing job (still processing or done) without charging again.

Order: middleware (declared size, uploads in flight) → sign-in → IP and user rate limits → options →
upload checks (streamed to disk) → page count and image size → one transaction (idempotency, batch
limits, queue length, daily page quota, charge, job stored as `queued`) → `202`. The dispatcher later
starts the job within the active-job caps and only then calls the OCR client. Options are
validated **before** the file is read and before the OCR client is called. The browser
only sends the advanced fields the user changed. Fields the platform never sends to the
service: `async` (always `false`: the service still queues PDFs over 10 pages, and the platform
follows those jobs) and `webhook_url`.

#### File validation (`backend/app/services/file_service.py`), in order

| Check | Rule | Error |
|---|---|---|
| Extension | `.pdf .jpg .jpeg .png .bmp .tif .tiff .webp` (the service's list) | `422 unsupported_file_type` |
| Declared MIME type | Must match the extension, or be generic (`application/octet-stream`, empty, ...) | `422 media_type_mismatch` |
| Size | ≤ `MAX_FILE_SIZE_MB` (alias `MAX_UPLOAD_MB`, default 50 MB). Checked from `Content-Length` in middleware, then from the parsed upload's size, then while streaming to disk in 1 MB chunks | `413 file_too_large` |
| Empty | > 0 bytes | `422 empty_file` |
| Magic bytes | The first bytes must be the format the extension claims | `422 file_content_mismatch` |
| Structure | PNG has an `IHDR` header; JPEG has a marker; BMP has a valid info-header size; TIFF ≥ 8 bytes; WebP has a `VP8`/`VP8L`/`VP8X` chunk; PDF contains at least one object | `422 file_damaged` |
| Pages | ≤ `MAX_PAGES_PER_DOCUMENT` (50) | `422 too_many_pages` |
| Image size | ≤ `MAX_IMAGE_MEGAPIXELS` (90 million pixels), read from the header with Pillow without decoding | `422 image_too_large` |

After these checks, a PDF that needs a password is unlocked with `pdf_password` (or refused with
`pdf_password_required` / `pdf_password_incorrect`), before the pages are counted.

What is **not** checked: whether the document actually decodes (a truncated PDF can pass). The OCR
service decodes it and answers `422` (mapped to `ocr_service_rejected_document`). The frontend preview
warns about damaged PDFs before upload, and asks for the password of a protected PDF (checked with
PDF.js) before **Process** is enabled.

The frontend repeats the extension, empty, size and magic-byte checks for instant feedback
(`frontend/src/utils/fileValidation.ts`); the backend never relies on them.

How a goal becomes service options (`backend/app/services/processing_policy.py`):

| Goal (label) | `describe_pictures` | `include_crops` | `mode` / `engine` | `export_formats` |
|---|---|---|---|---|
| `editable_copy` (Editable document) | false | true | not sent: the service's configured defaults apply | docx, md, html, json |
| `text_only` (Just the text) | false | false | not sent | txt, md, docx |
| `searchable_pdf` (Searchable PDF) | false | false | not sent | pdf |
| `tables` (Tables to a spreadsheet) | false | false | not sent | xlsx, csv, json |
| `key_information` (Extract key information; **not listed** since 14 Dec 2026, still accepted) | false | false | not sent | xlsx, csv, json (`result_view: "fields"`) |
| `accessible` (Screen-reader friendly) | true | true | not sent | html, docx |

No goal adds a new OCR service parameter: the service has none for searchable PDFs or key information.

The picture options (`extract_pictures`, `describe_pictures`; `PictureOptions` in
`processing_policy.py`) are applied on top of the table and any Advanced settings: they set
`include_crops` / `describe_pictures` to `true` for every goal except `searchable_pdf`, and never turn
anything off. The job stores the choice as `picture_options` and the resolved `options` in the
response show the result. Formulas and forms need no option: the service always reads formulas, and
form fields and checkboxes come from the platform's rules (see "Key information").

**Always `202`** (since the batch work): the job is stored as `queued` before any processing, and
the answer is `ProcessingJobResponse`
`{"status": "queued", "job_id", "poll_url": "/api/ocr/jobs/{job_id}", "batch_id"}`.
Poll `poll_url`; when the job is done it answers `200` with the `ProcessDocumentResponse` below:

```json
{
  "status": "completed",
  "goal": "tables",
  "options": {"mode": null, "engine": null, "describe_pictures": false, "include_crops": false},
  "expert_overrides_used": false,
  "uploaded_file": {"filename": "scan.pdf", "content_type": "application/pdf", "size_bytes": 1234, "detected_format": "pdf"},
  "result": { /* OcrResult, exactly as in §1.4 */ }
}
```

Errors: `{"error": {"code", "message", "details"?}}`. File and limit errors come from the upload
itself; processing errors (`ocr_service_*`, `invalid_ocr_response`, `internal_error`) are stored with
the failed job and returned by `GET /api/ocr/jobs/{id}` with their original status.

| Status | `code` | Cause |
|---|---|---|
| 413 | `file_too_large` | Over `MAX_UPLOAD_MB` (or rejected by the service as too large) |
| 422 | `unsupported_file_type` | Extension not accepted |
| 422 | `empty_file` | Zero bytes |
| 422 | `media_type_mismatch` | Declared MIME type contradicts the extension |
| 422 | `file_content_mismatch` | File content does not match its extension |
| 422 | `file_damaged` | Header or structure missing (truncated or fake file) |
| 422 | `invalid_request` | Missing file or invalid option value (e.g. unknown goal) |
| 422 | `expert_options_disabled` | `mode`/`engine`/`include_crops` or `describe_pictures=false` sent while Advanced settings are disabled (`extract_pictures=true` and `describe_pictures=true` are always accepted) |
| 422 | `ocr_service_rejected_document` | The service returned 422 (e.g. undecodable) |
| 502 | `ocr_service_failed` | Service 5xx |
| 502 | `ocr_service_auth_failed` | Service returned 401/403: the platform's key is wrong |
| 502 | `invalid_ocr_response` | Service reply does not match the contract |
| 503 | `live_service_not_configured` | `OCR_SERVICE_URL` is empty |
| 503 | `ocr_service_unreachable` | Connection to the service failed |
| 504 | `ocr_service_timeout` | No reply within `OCR_REQUEST_TIMEOUT`, or the service returned 504 |
| 500 | `internal_error` | Unexpected server error; details are logged, never returned |

Client-side errors (no HTTP status from the backend): `network_error` (backend unreachable), `timeout`
(no answer within `processing_timeout_seconds` + 30 s, or `VITE_PROCESS_TIMEOUT_SECONDS` if set) and
`invalid_response` (a `200` whose body is not a `ProcessDocumentResponse`, e.g. no `status: "completed"`).

**Long documents:** when the OCR service queues the document itself (PDFs over 10 pages) the platform job stays `running` and the job poller follows the
service job.

Every result (`200` or finished job) now also has `job_id` (the platform's id for the stored
document), `corrections` (saved corrections, `{}` at first), `expires_at` (ISO 8601, UTC) and
`exports`: all eleven formats in the order docx, pdf, xlsx, txt, md, csv, json, html, tex, jsonl,
images, each `{"format", "available", "reason"}` (see "Exports" below), and `fields`: the key information with the
user's field corrections applied, or `null` when none was extracted (see "Key information" below).

### `GET /api/ocr/jobs`

My documents, newest first: `[{job_id, filename, detected_format, size_bytes, goal, status
("queued"|"processing"|"done"|"failed"), created_at, expires_at, pages, batch_id,
started_at, completed_at, attempts, error_code, retryable}]`. Results are not included.

### `GET /api/ocr/jobs/{job_id}`

`202` with the same `ProcessingJobResponse` (`status` `queued` or `running`) while the job runs; `200`
with the `ProcessDocumentResponse` when done (same shape as a direct result, with saved
`corrections`). Also how a reloaded page gets its result back. A finished result is read from the
platform's store, not the service; the background poller stores results even if nobody is polling.
Errors: `404 job_not_found` (never started here, someone else's, deleted, expired after
`RETENTION_HOURS`, or lost by the service), `502 ocr_job_failed` (the service reported
`status: "error"`; its message is included), `502 job_interrupted` (the backend restarted while the
document was being sent; it is never re-sent automatically, use retry), plus the stored code and
status of any other failure (`504 ocr_service_timeout`, `503 ocr_service_unreachable`, ...).
Only jobs started through this platform are forwarded to the service.

### `GET /api/ocr/jobs/{job_id}/file`

The original upload, unchanged (`Content-Disposition: inline`, `Cache-Control: private, no-store`,
`X-Content-Type-Options: nosniff`, media type from the detected format). `404 job_not_found` otherwise.

### `PUT /api/ocr/jobs/{job_id}/corrections`

Body `{"corrections": {"<page>:<element>": "text", ...}}` (zero-based indexes, at most 10,000 entries,
20,000 characters each) replaces the saved corrections. `204`. `422 invalid_request` for bad keys or
lengths; `404 job_not_found` if the job is not finished, not yours, deleted or expired. The OCR result
itself is never changed.

### Key information (`backend/app/routes/fields.py`, rules in `backend/app/services/fields/`)

The `key_information` goal (`result_view: "fields"`) takes upload form fields `field_category`
(`general` default, `invoice`, `receipt`, `purchase_order`, `financial`, `application_form`,
`government_form`, `custom`) and a repeated `custom_field` (0-20 names, 1-60 characters, duplicates
ignored); a batch takes `field_category` / `custom_fields` in `POST /api/ocr/batches` and its documents
use those. Other goals ignore them. Invalid values: `422 invalid_request`. When the job finishes, the
deterministic rules run (no model) and `ProcessDocumentResponse.fields` holds the result with the
user's corrections applied (`null` when never extracted).

- `POST /api/ocr/jobs/{job_id}/fields/extract` body `{"category", "custom_fields"}`: any goal, runs the
  rules again (on the corrected text) -> `200 ReviewedFields`; keeps field corrections whose key still
  exists. `404 job_not_found`, `409 job_not_done`, `422 invalid_request`, `429 rate_limited`.
- `PUT /api/ocr/jobs/{job_id}/fields/corrections` body `{"corrections": {"<key>": {"values": [...]},
  "line_items": {"rows": [...]}, "checkboxes": {"c1": {"checked": true}}}}` replaces the whole map ->
  `200 ReviewedFields`. `values: []` = "not in the document". Value `source` is `user`, `ai` or
  `ai_inferred`. `checkboxes` holds the user's ticks per checkbox id (`checked` must be a JSON
  boolean; at most 300). `422 invalid_request` for unknown keys, unknown checkbox ids or invalid
  values, `409 fields_not_extracted`, `404 job_not_found`. The browser sends the whole map, so a tick
  is saved together with the existing field and line-item corrections.

Values are document text with `page`/`element` (0-based) and `evidence`; `normalized` is an ISO date,
a plain decimal or a cleaned reference only when certain (an ambiguous date such as 03/04/2024 stays
`null`). Missing fields have `status: "missing"` and no values. Stored in the job (`field_request`,
`fields`, `field_corrections`) and deleted with it.

**Form fields and checkboxes (Priority 2, `services/fields/forms.py`).** `ReviewedFields` has two
more lists, both `null` when not found or for key information extracted before they existed:

```
"form_fields": [{"id": "f1", "label": "IC No", "value": "900101-14-5678", "page": 0, "element": 1,
                 "evidence": "IC No: 900101-14-5678"}] | null
"checkboxes":  [{"id": "c1", "label": "Female", "group": "Gender", "checked": false, "page": 0,
                 "element": 3, "evidence": "☐ Female", "corrected": false, "original_checked": false}] | null
```

- `form_fields` is filled for the `application_form`, `government_form` and `general` categories
  (`null` for the others): every labelled line (`Label: value`, the label at most 8 words and 60
  characters, the value not empty) and every table row with exactly two filled cells, in reading
  order. Headings, captions, page headers/footers and lines holding checkboxes are left out;
  duplicates (same label and value) are dropped; at most 300. **Read-only:** to fix one, correct the
  OCR text and run `fields/extract` again.
- `checkboxes` is filled for every category when any box is found. A box is a **glyph in the
  recognised text**: unchecked `☐ □ ▢ ❏ [ ] ( )`, checked `☑ ☒ ✓ ✔ ✗ ✘ ⊠ ■ [x] [X] [✓] (x)`. One
  line can hold several (`[x] Email [ ] Phone` gives two). The label is the text after the glyph up
  to the next one (`Label ☐` is accepted too). The group is the text before the first glyph on the
  line when it ends in `:` (`Gender: ☐ Male ☒ Female`), otherwise a short `Label:` line (at most 6
  words) at most 4 elements before it on the same page with nothing else in between (English or
  Malay, e.g. `Jantina:`). Table cells are scanned too; at most 300.
- `checked` is the reviewed state (the user's tick when there is one), `original_checked` the state
  read from the text, `corrected` whether the user changed it. "Extract again" keeps a tick only when
  the new extraction has a box with the same id **and** the same label, group, page and element (ids
  are numbered in reading order, so after a text correction an id can name another box).
- The built-in field `selected_answers` (application forms) now lists the labels of
  the ticked boxes found by the same detector.
- **Limits, stated in the UI and in the exports:** the OCR service has no checkbox element, so a box
  is found only when the OCR wrote it as a glyph. A tick the model returned some other way (live
  evidence, 2026-12-14: one ticked box came back as a `Picture` element, with its label alone) is
  missing.

### `DELETE /api/ocr/jobs/{job_id}`

Deletes the job document (result, corrections and key information), the stored file, every ZIP
export that contains it and its AI tool tasks (including `compare` tasks of other documents whose
`params.other` is this one), at once: `200 {"status": "deleted", "job_id"}`. `404 job_not_found` if it does not
exist or is not yours.

### `POST /api/ocr/jobs/{job_id}/retry`

Puts a **failed** document back in the queue with the same file and options: `202`
`ProcessingJobResponse`. Its pages are not charged again (unless they were refunded because the
service never got it). Errors: `404 job_not_found`; `409 not_retryable` (not failed);
`409 retry_limit_reached` (`MAX_JOB_ATTEMPTS` tries used); `429 retry_too_soon` (timed out or
interrupted less than `OCR_REQUEST_TIMEOUT + 60 s` ago, the service may still be working on it;
`Retry-After: 60`); `429 queue_full`; `429 daily_page_quota_exceeded` (only when pages are charged again).

### Batches

A batch groups up to `MAX_FILES_PER_BATCH` documents with one goal. Totals per batch:
`MAX_BATCH_SIZE_MB` and `MAX_BATCH_PAGES`. Each document is still an ordinary job (own id, result,
retry, delete) with a `batch_id`.

| Method and path | Answer |
|---|---|
| `POST /api/ocr/batches` | Body `{"goal", "planned_documents", "field_category"?, "custom_fields"?, "extract_pictures"?, "describe_pictures"?, "part_number"?, "part_count"?}` (`field_category`/`custom_fields` for `key_information` only; the picture options as for `POST /api/ocr/process`, stored on the batch as `picture_options` and used for every document added to it) → `201 BatchSummary`. More than `MAX_FILES_PER_BATCH` planned → `422 batch_limit_exceeded`. A selection split into several batches numbers them with `part_number` of `part_count` (both or neither; returned in `BatchSummary`, shown as "Batch 1 of 3") |
| `POST /api/ocr/process` with form field `batch_id` | Adds one document (as above). Limits are checked against what the batch already holds |
| `POST /api/ocr/batches/{id}/uploads-finished` | The browser has sent everything it will send (some files may have been refused) → `BatchSummary` |
| `GET /api/ocr/batches` | My batches, newest first → `[BatchSummary]` |
| `GET /api/ocr/batches/{id}` | `BatchDetail` = `BatchSummary` + `items` (`StoredDocument[]`, no results). Cheap enough to poll every 2 s |
| `DELETE /api/ocr/batches` | Clears the batch history: every *finished* batch is removed from the list; its documents are kept (still in My documents, no longer grouped). Batches still uploading or processing stay → `{"cleared": <count>}` |
| `DELETE /api/ocr/batches/{id}` | Deletes the batch, every document (queued ones get their pages back), every ZIP export containing one of them and their AI tool tasks → `{"status": "deleted", "job_id": "<batch id>"}` |

`BatchSummary`: `{batch_id, goal, planned_documents, documents, pages, size_bytes,
counts: {queued, processing, done, failed}, finished, created_at, expires_at}`.
`finished` is true when done + failed reaches `planned_documents` (or the documents really uploaded,
after `uploads-finished`). Unknown, deleted, expired or someone else's batch → `404 batch_not_found`.
A batch expires with its documents (`RETENTION_HOURS` after its last upload).

### Exports (`backend/app/routes/exports.py`)

Every export file is generated on the server (`backend/app/services/exports/`) from the stored
result with the saved corrections applied; the browser only downloads it. All routes need sign-in
and see only the caller's documents and exports (anything else is `404`).

**One document:** `GET /api/ocr/jobs/{job_id}/export?format=<fmt>[&table=N][&language=en|ms]`

| Parameter | Notes |
|---|---|
| `format` | `docx`, `pdf`, `xlsx`, `txt`, `md`, `csv`, `json`, `html`, `tex` (LaTeX), `jsonl` (AI knowledge base) or `images` (ZIP of the picture images) (otherwise `422 invalid_export_format`) |
| `table` | CSV only (1-based, numbered like the review page): just that table. Without it, a document **with key information** gets the key-information CSV (`<name>-ocr-key-information.csv`: field, value, normalised, source, page (1-based), evidence), or with line items, form fields or checkboxes a ZIP of `key-information.csv` plus `line-items.csv`, `form-fields.csv` (Label, Value, Page, Evidence) and `checkboxes.csv` (Group, Label, Ticked Yes/No, Page, Corrected), each only when present (`<name>-ocr-key-information.zip`); otherwise a document with several readable tables gets a ZIP of one CSV per table (`<name>-ocr-tables.zip`). `table` with another format → `422 invalid_request` |
| `language` | `en` (default) or `ms`: the language of the labels written inside the file ("Page 1", "Table 1", sheet names, image labels). The frontend sends the interface language. Document text is never translated |

`200` with the file as an attachment (`Content-Disposition` with an RFC 5987 `filename*`, e.g.
`invoice-ocr.xlsx`, `invoice-ocr.tex`, `invoice-ocr-knowledge-base.jsonl`, `invoice-ocr-images.zip`;
`Cache-Control: no-store`). Media types of the new formats: `tex` `application/x-tex; charset=utf-8`,
`jsonl` `application/x-ndjson; charset=utf-8`, `images` `application/zip`. Errors: `404 job_not_found`, `409 job_not_done`,
`422 export_unavailable` (`details`: `format`, `reason`), `422 invalid_export_format`,
`429 rate_limited`. At most `EXPORT_SINGLE_CONCURRENCY` files are generated at once; other requests wait.

When key information was extracted it is included, with the field corrections applied: JSON
`fields`; Excel "Key information" (Field, Value, Normalised, Source, Page, Evidence; one row per value,
a missing field as one row with source "Not found") and "Line items" sheets right after Summary;
HTML, Word and Markdown a "Key information" section before the content. Source labels are
translated (`language`). HTML and Word also carry a screen-reader-oriented structure (see
ARCHITECTURE.md §5.7); no accessibility standard conformance is claimed. Form fields and checkboxes
(Priority 2), when present: JSON `fields.form_fields` / `fields.checkboxes`; Excel sheets "Form
fields"/"Medan borang" (Label, Value, Page, Evidence) and "Checkboxes"/"Kotak semak" (Group, Label,
Ticked Yes/No or Ya/Tidak, Page, Corrected); the CSV files above; "Form fields" and "Checkboxes"
sections in Markdown, HTML and Word, where the state is written in words ("Ticked"/"Not ticked"),
not only as a glyph, followed by the note "Read from the recognised text. A tick the OCR could not
read may be missing."

**The three Priority 2 formats** (the frontend lists them under *More formats*):

- **`tex`** (`services/exports/latex.py`): one standalone LaTeX file meant for pdflatex. Packages
  only `inputenc`, `fontenc`, `lmodern`, `amsmath`, `amssymb`, `array`, `makecell`, `multirow`,
  `graphicx` (never used to include a file) and `hyperref`. `\title` is the document name, then
  `\maketitle` (no date); `\clearpage` and a `% Page N` comment between OCR pages. Title →
  `\section*`, Section-header → `\subsection*`, Text → escaped paragraph, Caption → `\textit{}`,
  Table → the OCR `tabular` only if it passes the safety allow-list (else rebuilt from the parsed
  cells, else escaped text), Formula → `\[ ... \]` only if it passes the allow-list (else an escaped
  `\texttt{}` paragraph), Picture → a framed placeholder with "Picture", the generated description
  labelled "(generated)" and any text inside it (no image embedded). Key information, when extracted,
  comes first (fields, line items, form fields, checkboxes as `$\square$` / `$\boxtimes$`). Text
  escapes `\ { } $ & # ^ _ % ~`; characters pdflatex cannot typeset with these packages (emoji, most
  non-Latin scripts) are left out, with a comment at the top of the file saying so. **Compiling the
  file with pdflatex has not been verified** (no TeX installation on the development machine or the
  server); the compile test is skipped there.
- **`jsonl`** (`services/exports/knowledge_base.py`): one JSON object per line (UTF-8, not
  ASCII-escaped, deterministic). Line 1:
  `{"record": "document", "schema": "ocr-platform.knowledge-base/1", "document": {"job_id", "name",
  "pages", "goal", "created_at", "completed_at"}, "notes": [...]}`. Every other line is a chunk:
  `{"record": "chunk", "id": "<job_id>:<n>", "page", "pages", "section", "kind", "text", "chars",
  "elements", "generated", "corrected"}`, where `page`/`pages` are 1-based, `elements` are 0-based
  `[page, element]` pairs, `section` is the Title/Section-header path so far and `kind` is `text`,
  `table`, `picture`, `formula` or `key_information`. Text chunks pack consecutive Text, Caption and
  list elements under one heading on one page up to 1,500 characters (a longer element is split at a
  sentence end or space); one chunk per table (Markdown pipe rows when it reads as a grid); pictures
  only when they have a description or text (`generated: true` when the generated description is
  used); formulas as their LaTeX; one `key_information` chunk first when extracted. `corrected` is
  true when any of the chunk's elements was corrected. Page headers and footers are left out; no
  owner or user ids appear.
- **`images`**: the picture images as a ZIP (`page-P-picture-N.png` plus `descriptions.txt`), now
  also as a single download (it was batch-ZIP only).

The HTML export now writes formulas as **MathML** (`<math display="block" alttext="...">`, made by
the `latex2mathml` library and then rebuilt from an allow-list of MathML element and attribute
names; see `services/exports/mathml.py`). On any conversion problem, output over 50 kB or anything
outside the allow-list, the formula keeps the earlier readable-text rendering (`role="math"`,
`aria-label`); the LaTeX source stays in a `<details>` either way.

**Availability reasons** (in `ProcessDocumentResponse.exports` and in `export_unavailable`):

| `reason` | Meaning |
|---|---|
| `no_tables` | xlsx/csv: the document has no table and no key information (csv: no table that reads as a grid; also for `table=N` that is not a grid) |
| `no_text` | Nothing recognised to export in this format (docx, md, html, tex, jsonl: no content and no key information) |
| `no_positions` | pdf: no element has a usable box |
| `original_missing` | pdf: the original upload is no longer stored |
| `unsupported_source` | pdf: the source cannot be rebuilt (unreadable file, or an encrypted PDF that does not open with an empty password; PDFs unlocked with `pdf_password` are stored unlocked, so this applies only to files stored before that) |
| `table_not_found` | csv: `table` is beyond the document's tables |
| `no_images` | `images` format (single download or ZIP): the document has no picture crops (upload with `extract_pictures=true`, or a goal that saves crops) |

Searchable PDF sources: PDF, PNG, JPEG, BMP, WebP and TIFF (multi-page TIFF included). Text is placed
per block (the service gives one box per block, not per word); the font covers Latin-1, Malay,
common symbols and readable maths, not CJK, Arabic or Tamil; JPEG EXIF orientation is not applied.

**Several documents as one ZIP (background):**

| Method and path | Answer |
|---|---|
| `POST /api/ocr/exports` | Body `{"format", "job_ids"?: [...], "batch_id"?, "language"?: "en"\|"ms"}`, exactly one of `job_ids` (1..`EXPORT_MAX_DOCUMENTS`) and `batch_id` (all its documents). `format`: any of the eleven above (`images`: picture crops + `descriptions.txt`) → `202 ExportJob`. Errors: `422 invalid_export_format`, `422 invalid_request` (both or neither of job_ids/batch_id), `422 export_empty`, `422 export_too_many_documents`, `404 job_not_found` / `batch_not_found` (never says which document), `429 export_limit` |
| `GET /api/ocr/exports[?batch_id=...]` | My live exports, newest first → `[ExportJob]` |
| `GET /api/ocr/exports/{id}` | One `ExportJob` (poll for progress) |
| `GET /api/ocr/exports/{id}/download` | The ZIP (`OCR_Batch_Results.zip`) once `status` is `done`; otherwise `409 export_not_ready` |
| `DELETE /api/ocr/exports/{id}` | Deletes the export and its file now → `{"status": "deleted", "export_id"}`. One still being built stops at its next document |

`ExportJob`: `{export_id, status: queued|running|done|failed, format, batch_id|null, total, completed,
failed, skipped, created_at, expires_at, download_url|null, error_code|null}`. Progress is the number
of documents handled so far, never a guessed percentage. Selected documents that all belong to one
batch make the export belong to that batch, so the batch page finds it again.

ZIP layout: `OCR_Batch_Results/<unique safe name>.<ext>` per exported document (CSV:
`<name>-key-information.csv` and, when present, `<name>-line-items.csv`, `<name>-form-fields.csv` and
`<name>-checkboxes.csv` when key information was extracted, then
`<name>-table-N.csv` per readable table; images: `<name>-images/...`) and `OCR_Batch_Results/batch_summary.json`
`{export_id, batch_id, format, submitted, exported, failed, skipped, items: [{job_id, file|null,
status: exported|failed|skipped, reason|null}]}`. Only finished documents are exported; others are
`skipped` (`not_found`, `not_done`, `export_unavailable:<reason>`); one failure (`export_failed`)
never stops the rest. An export's `expires_at` is the earliest `expires_at` of its documents, and
deleting any of its documents deletes it.

### `POST /api/ocr/compare` (`backend/app/routes/compare.py`, `backend/app/services/compare.py`)

Compares two of the caller's finished documents. Body `{"first": job_id, "second": job_id}`
(unknown fields rejected) → `200 Comparison`. The comparison is computed on each request, in a
worker thread, from both documents' **reviewed** text (the user's corrections applied), and is
**never stored**. No model is involved.

| Status | `code` | Cause |
|---|---|---|
| 422 | `same_document` | `first` equals `second` (checked first) |
| 422 | `invalid_request` | Missing or malformed ids, unknown fields |
| 429 | `rate_limited` | Shares the per-user `EXPORT_RATE_LIMIT_PER_MINUTE` budget with single downloads |
| 404 | `job_not_found` | Either document is unknown, expired, deleted or someone else's (never says which) |
| 409 | `job_not_done` | Either document has not finished processing |

```
Comparison = {"v": 1,
 "first":  {"job_id", "name", "pages", "goal", "completed_at"}, "second": {...},
 "identical": bool,
 "summary": {"added", "removed", "changed", "unchanged", "numbers", "dates", "structure"},
 "changes": [ {"op": "equal", "count": n}
            | {"op": "added",   "second": {"page", "text"}}
            | {"op": "removed", "first":  {"page", "text"}}
            | {"op": "changed", "first": {...}, "second": {...},
               "segments": [{"op": "equal" | "insert" | "delete", "text"}]} ],
 "numbers": [{"first", "second", "first_page", "second_page", "context"}],
 "dates":   [{"first", "second", "first_normalized", "second_normalized", "first_page", "second_page", "context"}],
 "structure": [{"kind": "pages" | "headings" | "tables" | "pictures" | "formulas" | "table_shape",
                "first", "second", "detail"}],
 "fields": [{"key", "label": {"en", "ms"} | str, "first": [str], "second": [str]}] | null,
 "truncated": bool}
```

- **Lines.** One line per text line of every Title, Section-header, Text and Caption element, plus
  one line per table row (cells joined by ` | `), each with its page (0-based). Lines are compared
  with whitespace and case normalised (`difflib.SequenceMatcher`, `autojunk=False`). In a block of
  replaced lines, lines are paired in order (a line may look up to 8 lines ahead for its partner);
  a pair whose word similarity is below 0.4 is shown as removed + added instead of changed. A
  changed pair carries word-level `segments` for highlighting; runs of equal lines are collapsed.
- **Numbers and dates** come from changed pairs only: amounts, percentages and plain numbers (not
  parts of codes such as `INV-2024-001`), and dates found by the key-information date detector
  (`fields.rules.find_dates`, with the same normalisation: an ambiguous date keeps
  `*_normalized: null`), listed when they differ at the same position in the pair.
- **Structure:** page count, headings only in one document (`first` = removed, `second` = added),
  number of tables, pictures and formulas, and `table_shape` (rows×columns; `detail` is the table
  number) for tables with the same number.
- **Fields:** only when both documents have key information; only fields whose reviewed values differ.
- **Limits:** at most 20,000 lines per side, 3,000 `changes` entries and 1,000 numbers or dates;
  text is clipped to 1,000 characters (context to 200). `truncated: true` whenever a limit cut
  something. When many lines are repeated in both documents (e.g. thousands of identical "Total"
  lines) the most repeated ones stop anchoring the diff, which keeps it fast
  ([PERFORMANCE.md](PERFORMANCE.md)).
- Nothing from the documents is logged.

### AI document tools (`backend/app/routes/ai_tools.py`, `backend/app/services/ai_tools/`)

Background tasks that send a finished document's **reviewed** text (the user's corrections applied)
to the configured model server (`LLM_*`, Ollama). Never the original file. All routes need sign-in
and see only the caller's documents (`404 job_not_found` / `ai_task_not_found` otherwise).

| Method and path | Answer |
|---|---|
| `POST /api/ocr/jobs/{job_id}/ai` | Body `{"tool", "consent": true, "language": "en"\|"ms", "params": {...}}` (unknown fields rejected) → `202 AiTask` |
| `GET /api/ocr/jobs/{job_id}/ai` | This document's tasks, newest first → `[AiTask]` |
| `GET /api/ocr/jobs/{job_id}/ai/{task_id}` | One task (poll while `queued`/`running`) |
| `DELETE /api/ocr/jobs/{job_id}/ai/{task_id}` | Deletes it (a running task stops) → `{"status": "deleted", "task_id"}` |
| `POST /api/ocr/jobs/{job_id}/ai/{task_id}/suggestions/{s<n>}` | Body `{"status": "accepted"\|"rejected"}` → `AiTask`. Only records the decision for a finished `review` or `fields` task (else `422 invalid_request`); applying it is a separate, undoable correction made by the browser |

| `tool` | `params` | `result` |
|---|---|---|
| `summary` | `{"length": "short"\|"detailed"}` | `{overview, key_points: [{text, pages}], important_dates, action_items, pages_covered}`; long documents are summarised in chunks and combined |
| `translation` | `{"target": "en"\|"ms", "source": "auto"\|"en"\|"ms"}` | `{source_language, target, pages: [{page, text}]}`, page by page, headings kept. Same source and target (or an auto-detected source equal to the target) → `422 invalid_request` |
| `question` | `{"question"}` (1–1000 chars) | `{answer, found, citations: [{page, excerpt, verified}]}` over the most relevant pages only |
| `find` | `{"request"}` (1–500 chars) | `{items: [{label, value, page, excerpt, verified}], found}` |
| `review` | `{"pages": [0-based] \| null}` | `{suggestions: [{id, page, element, original, suggestion, reason, status}]}` (OCR mistakes: spelling, character, broken_word, spacing, paragraph, inconsistency; tables, pictures and formulas are not reviewed) |
| `fields` | `{}` (needs extracted key information, else `409 fields_not_extracted`) | `{suggestions: [{id, key, value, page, evidence, verified, status}]}` for missing and custom fields |
| `compare` | `{"other": job_id}`: the second document (this job is the first). Must be the caller's and finished (`404 job_not_found` / `409 job_not_done`); the job itself → `422 same_document` | `{overview, differences: [{text, first_pages, second_pages, importance: high\|medium\|low}]}`, at most 15 differences, possibly none. The model reads the deterministic comparison above, compacted to at most `AI_CHUNK_CHARS` (the changes with their page numbers, structure and key-information differences), not the two full documents. Page numbers that do not exist in the document concerned are dropped |

`AiTask`: `{id, job_id, tool, status: queued|running|done|failed, language, params, created_at,
updated_at, started_at, finished_at, expires_at, progress: {done, total}, result|null,
error_code|null, model|null, pages_used: [0-based]}` (no owner). Pages are 0-based in results.

- **Consent** is checked first: `consent` must be literally `true`, else `422 consent_required`. Then
  `503 assistant_disabled` (no model configured), `422 invalid_request` (params), the assistant rate
  limit (`429 assistant_rate_limited`), ownership (`404`), `409 job_not_done`, length
  (`422 document_too_long` for summary, translation and review over `AI_MAX_DOCUMENT_CHARS`; never cut
  silently) and the active-task cap (`429 ai_limit`, `AI_MAX_ACTIVE_PER_USER`, `Retry-After: 10`).
- Each model request carries at most `AI_CHUNK_CHARS` of text (whole pages where possible).
  `question` and `find` send only the most relevant pages (term overlap, English and Malay stop
  words removed; `find` reads every chunk of a short document) and report them in `pages_used`.
- Replies are requested as JSON (Ollama `format` with a schema), validated, retried once if
  invalid, then the task fails with `assistant_invalid_response`. Other failures:
  `assistant_timeout`, `assistant_unreachable`, `assistant_model_missing`, or `interrupted` (stopped
  by two restarts).
- Citations, excerpts and evidence get `verified: true` only when the quoted text is found
  (whitespace and case normalised) on that page. Review suggestions are kept only when `original`
  occurs in that element's current text and differs from the suggestion.
- The document text sits between the untrusted-document delimiters of `services/llm/prompt.py`
  (copies inside the document are neutralised), with the task instruction last.
- Tasks expire with their document, are deleted with it (job or batch DELETE, expiry sweep) and are
  requeued after a restart.
- **`compare` tasks** store `params.other`. Consent covers **both documents' text** (the consent
  dialog says so). The task's `expires_at` is the earlier of the two documents' expiry times, and
  deleting **either** document (job DELETE, batch DELETE, or the expiry sweep finding it gone)
  deletes the task, so it never keeps text from a deleted document. If the other document is gone
  when the worker picks the task up, the task is dropped. `pages_used` lists pages of the first
  document only.

### `GET /api/ocr/media/{job_id}/{filename}`

A picture crop (`image/png`) for an `image_url` of the form `/media/{job_id}/picture_N.png`, fetched
from `{OCR_SERVICE_URL}/media/...` with the platform's key. Only for results this platform returned to the same session; other ids or names give `404
media_not_found` (or `422` for a malformed name). A non-PNG or oversized reply from the service is
`502 invalid_ocr_response`.

#### How the frontend handles responses

- `202`: the browser polls the job (single upload) or opens the batch page `/batches/{batch_id}`.
- `200` from the poll with a valid body: becomes the current document; the review page opens at `/review/{job_id}`.
- Errors: shown on the upload page. Network, timeout, invalid response and 5xx offer **Try again**;
  file problems (4xx) ask for a different file. A failed run never leaves an old result on screen.

---

### `GET /api/assistant/status`

```json
{"enabled": true, "available": true, "mode": "live", "provider": "ollama", "model": "gemma4:e4b",
 "reason": null, "max_message_chars": 2000, "max_context_chars": 12000,
 "model_location": "platform_server"}
```

`mode` is `disabled` or `live`. When not available, `reason` is one of `assistant_disabled`,
`assistant_not_configured` (no `LLM_MODEL`), `assistant_unreachable`, `assistant_model_missing`. When enabled
this calls Ollama's `GET /api/tags`. Never includes `LLM_BASE_URL` or `LLM_API_KEY`.
`model_location` tells the consent text where shared document text would go:
`platform_server` (`LLM_BASE_URL` is this machine: `localhost`/loopback) or `other_server`.

### `POST /api/assistant/chat`

JSON body (unknown fields are rejected with `422`, so the browser cannot choose the model, server,
key or system prompt):

```json
{"message": "What is the invoice total?", "language": "en",
 "history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}],
 "include_document_context": true, "document_context": "INVOICE 2291\nJumlah Bayaran RM 4,500"}
```

| Field | Rules |
|---|---|
| `message` | Required, not blank, at most `LLM_MAX_MESSAGE_CHARS` (else `422 message_too_long`; hard cap 8000) |
| `language` | `en` or `ms` (default `en`); the reply language unless the user asks otherwise |
| `history` | Up to 50 turns (hard cap); roles `user`/`assistant` only; the backend keeps the last `LLM_MAX_HISTORY_MESSAGES` |
| `include_document_context` / `document_context` | Document text is used only when the flag is true **and** text is sent; cut to `LLM_MAX_CONTEXT_CHARS` (hard cap 200 000, else `422`) |

Response:

```json
{"reply": "The invoice total is RM 4,500.", "language": "en", "mode": "live", "provider": "ollama",
 "model": "gemma4:e4b", "document_context_used": true, "document_context_truncated": false}
```

Errors use the usual shape. Codes: `assistant_disabled` (503), `assistant_not_configured` (503),
`assistant_unreachable` (503), `assistant_model_missing` (503), `assistant_timeout` (504),
`assistant_failed` (502), `assistant_invalid_response` (502), `message_too_long` / `invalid_request`
(422). A failure is never answered with made-up text.

## 3. Testing without the real service (test-only fakes)

The platform has no mock or demo mode: every result comes from the OCR service at `OCR_SERVICE_URL`.
For tests and browser walkthroughs, `backend/tests/fakes/` holds a **fake OCR service**
(`ocr_service.py`: `POST /ocr`, `GET /ocr/jobs/{id}`, `GET /media/...`, `GET /health`, optional Bearer
key) and a **fake Ollama** (`ollama.py`). The backend tests connect the real `LiveOcrClient` and Ollama
client to them in-process, so the whole HTTP path (options, key, status mapping, jobs, media proxy) is
exercised. For walkthroughs they run standalone from `backend/`:

```bash
.venv/bin/python -m tests.fakes.serve --ocr-port 8088 --llm-port 11435 [--api-key KEY] [--ocr-delay S] [--job-seconds S] [--model NAME]
```

with the backend set to `OCR_SERVICE_URL=http://127.0.0.1:8088`, `LLM_ENABLED=true`,
`LLM_BASE_URL=http://127.0.0.1:11435` and `LLM_MODEL=fake-model:latest` (the fake's default).

The fake chooses a synthetic fixture (`backend/tests/fakes/fixtures/`) by a keyword in the uploaded
file name (lower-cased, `-` and spaces read as `_`, first match wins):

| Keyword | Fixture | Demonstrates |
|---|---|---|
| `long_document` | `long_document.json` | 12 pages processed as a background job: `202`, then queued → running → done over `--job-seconds` (default 4 s) |
| `multi_page` | `multi_page.json` | 3-page PDF, text layer, `ocr_source: text_layer` |
| `quality` | `quality_warnings.json` | Fallback engine with confidences, trimmed page, truncated table, `review` quality |
| `picture` | `pictures.json` | Pictures with descriptions, crop URLs, a failed caption + warning |
| `formula` | `formula.json` | LaTeX formulas |
| `table` | `table.json` | Caption + LaTeX `tabular` |
| `injection` | `injection.json` | Normal text plus a line that tries to instruct the AI model (prompt-injection test) |
| `receipt` | `receipt.json` | A receipt for key information |
| `checkbox_form` | `checkbox_form.json` | A synthetic registration form with checkbox glyphs exactly as the live model returned them on 2026-12-14 (`☐ Female`, `☐ Yes`, `☒ No`, `☑ I agree to the terms`, `[x] Email [ ] Phone`, group lines such as `Gender:`), including one ticked box returned as a `Picture` with its label `Male` alone (matched before `application_form`) |
| `application_form` | `application_form.json` | An application form for key information |
| `invoice` | `invoice.json` | An invoice with line items (matched after `table`, so `invoice-table.pdf` still picks the table) |
| `empty` | `empty.json` | `empty` page and a fragmented text-layer page |
| `fail` | `failure.json` | Service `502` with a `detail` message |
| *(none)* | `standard_text.json` | Title, headers, text, remapped `List-item`/`Page-footer` |

- Fixtures are validated by the tests: each must round-trip through the Pydantic `OcrResult` model with
  no missing or unknown fields, have bboxes in 0..1, and have `confidence` only on `nemoretriever-ocr` elements.
- Like the real service, the fake gives each request a fresh `job_id` and the uploaded `document_name`,
  and applies the picture options: without picture descriptions, `description` is `""` and
  caption-failure warnings are dropped; without crops, `image_url` is `null`. `mode` and `engine` are
  not simulated. Its `/media/...` answers a small generated PNG.
- `--ocr-delay` (default 0.8 s) makes the loading state visible.
- The fake Ollama answers structured requests (the AI document tools, `format` = JSON schema) with
  deterministic, schema-valid JSON chosen by the `TOOL: <name>` line of the system prompt, quoting
  real lines of the document so citations and evidence verify (`tests/fakes/fake_tools.py`; for
  `compare`, one difference per ADDED / REMOVED / CHANGED line of the list it is given). Tests can
  queue raw (e.g. invalid) replies. It is not a model: it says nothing about real answer quality.
- None of this is reachable from the application code: `app/` has no fixtures and no fallback.

---

## 4. Going live (for the supervisor)

1. In `backend/.env` set:

   ```env
   OCR_SERVICE_URL=http://<service-host>:8088
   OCR_SERVICE_API_KEY=<one of the service's keys, or empty if the service is open>
   OCR_REQUEST_TIMEOUT=120
   ```

2. Restart the backend. `GET /api/health` should show `"live_service_configured": true` and
   `"ocr_service": "ready"`, and the header shows no *OCR service unavailable* badge.
3. Upload a small synthetic document (≤ 10 pages so the service answers synchronously).

### Handover checklist (end of Week 1)

What the supervisor needs to provide or decide; nothing else in the platform has to change.

| # | Item | Where | Notes |
|---|---|---|---|
| 1 | Service base URL | `OCR_SERVICE_URL` in `backend/.env` | Without the `/ocr` path, no trailing slash, e.g. `http://ocr-host:8088` |
| 2 | API key (if the service has `OCR_SERVICE_API_KEY` set) | `OCR_SERVICE_API_KEY` in `backend/.env` | Sent only as `Authorization: Bearer <key>` from the backend. Never in the frontend, never in a `VITE_*` variable, never committed (`.env` is git-ignored; only `.env.example` with empty values is tracked) |
| 3 | Check the connection | `GET /api/health` | Restart the backend; health shows `"ocr_service": "ready"` |
| 4 | Timeout | `OCR_REQUEST_TIMEOUT` (default 120 s) | The browser automatically waits this + 30 s |
| 5 | Browser origin(s) of the deployed frontend | `CORS_ORIGINS` | Comma-separated, e.g. `https://ocr.example.com` |
| 6 | Frontend API URL | `VITE_API_BASE_URL` in `frontend/.env.local` (build time) | Default `http://localhost:8000/api` |
| 7 | Client-facing deployment | `APP_ENV=production` (or `EXPERT_MODE=false`) | Hides Advanced settings and Technical details |
| 8 | Confirm open questions | Below | `OCR_DEFAULT_MODE`, bbox convention, crops, async jobs |

The live adapter is `backend/app/services/live_ocr.py` (`LiveOcrClient`). It is the only file that
talks to the service; it receives everything through `Settings` (`backend/app/config.py`), so no code
edit is needed to point it at a different host or key.

### Behaviour with and without `OCR_SERVICE_URL`

| `OCR_SERVICE_URL` | Result |
|---|---|
| set | `LiveOcrClient` calls `POST {OCR_SERVICE_URL}/ocr`. `/api/health` reports the service's own health; the header shows **OCR service unavailable** / **partly unavailable** when it is not `ready` |
| empty | Backend starts with a warning; `/api/health` shows `"ocr_service": "not_configured"` and every processing request fails with `503 live_service_not_configured`. **Never falls back to sample data** |

Settings are read once at startup; changing them needs a backend restart. The removed
`OCR_MOCK_MODE`, `OCR_MOCK_DELAY_SECONDS`, `OCR_MOCK_JOB_SECONDS` and `LLM_MOCK_MODE` are ignored if
still present in a `.env`.

### What review, correction and export expect from a live result

Nothing new on the service side: review and correction run in the browser, and every export is
generated by the backend (`services/exports/`), all from the `OcrResult` the service already returns
(contract v2.3, unchanged; no new service parameters). They rely on:

- `pages[].page_number` (zero-based) and the order of `elements` on a page: corrections are keyed by
  `page_number:element index`, so the result must not be re-ordered after it is shown (it is not).
  The exporter applies the saved corrections with the same keys.
- `Table.text` as a LaTeX `tabular`: simple tables become editable grids, CSV and Excel sheets; merged
  cells (`\multicolumn`/`\multirow`) are merged in Word, Excel and HTML, kept in the first cell in
  CSV, and written as LaTeX source in Markdown. Tables that cannot be read as a grid stay as source.
  The live model marks header cells with `\thead{...}`; both table readers (backend
  `services/exports/common.py`, frontend `utils/latexTable.ts`) now keep the text and drop the
  command (also `\makebox`, `\textnormal`, `\textup`, `\textsc`). Before this fix the markup leaked
  into translations and stopped invoice line items from being found. **A live re-check after deploy
  is still pending.**
- `Formula.text` as LaTeX (corrected as source; exported as `$$...$$` in Markdown, MathML in HTML,
  `\[ ... \]` in LaTeX when it passes the allow-list, readable text elsewhere).
- Checkbox glyphs inside Text elements (`☐`, `☒`, `☑`, `[x]`, `[ ]` ...): read by the platform's
  form rules (see "Key information"). The contract has no checkbox element.
- `bbox` per element (block level): the searchable PDF places each block's text in its box. The
  service has no word or line geometry, page size or rotation, so selection is approximate.
- `image_url` crops: fetched by the backend with the service key for Word, HTML and the ZIP `images`
  format; a crop that cannot be fetched is left out and marked as unavailable.
- Exports have been tested only against the fake OCR service and unit fixtures; **no recorded check
  against live OCR results yet**.

### AI assistant (independent of the OCR service)

The assistant uses its own model server, configured with `LLM_*` variables (README, "Environment
configuration"). Going live with the OCR service does not change it. For a shared deployment: run Ollama (or another server behind a new adapter) where only the
backend can reach it, set `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY` only if a proxy requires one.
Do not expose Ollama's port to browsers.

### Day 5 changes that affect going live

- None on the backend or the API at the time: correction ran in the browser, and the Day 5 exports
  were built there too (they have since moved to the server; see "Priority 0 changes" below).
- Technical details (raw JSON) on the review page now follows expert mode like Advanced settings.

### Priority 0 changes that affect going live

- All exports are generated on the server: new routes in `routes/exports.py`, new Python dependencies
  python-docx, openpyxl and reportlab (`pip install -r requirements.txt` again). The frontend no longer
  ships the `docx` and `pdf-lib` packages.
- Background ZIP exports write to `DATA_DIR/exports/` (needs disk space beside `DATA_DIR/files/`), and
  a new `exports` table is created at startup. Settings: `EXPORT_MAX_DOCUMENTS`, `EXPORT_CONCURRENCY`,
  `EXPORT_MAX_ACTIVE_PER_USER`, `EXPORT_RATE_LIMIT_PER_MINUTE`, `EXPORT_SINGLE_CONCURRENCY`
  (`backend/.env.example`).
- Export generation is CPU work on the backend host (in worker threads, capped by the settings
  above); its cost on real documents has not been measured.
- Goals: `searchable_pdf` added, `key_information` listed but refused (`422 goal_unavailable`) at the
  time (available since Priority 1); labels renamed (ids unchanged, so stored documents stay valid).
  No new OCR service parameters.
- CORS now exposes `Content-Disposition` and `Retry-After`; a reverse proxy in front of the backend
  must not strip them.

### Priority 1 changes that affect going live

- **Still no new OCR service parameters.** Key information is found by platform rules on the result
  the service already returns; password-protected PDFs are unlocked by the platform (the service has
  no password option), so the service only ever receives unlocked PDFs.
- New dependency `cryptography` (lets pypdf open AES-encrypted PDFs); `pip install -r
  requirements.txt` again.
- A new `ai_tasks` table is created at startup. New settings `AI_MAX_ACTIVE_PER_USER`,
  `AI_MAX_DOCUMENT_CHARS`, `AI_CHUNK_CHARS`, `AI_CONCURRENCY`, `AI_WORKER_ENABLED`
  (`backend/.env.example`). The AI document tools need `LLM_ENABLED=true` and a model that supports
  Ollama structured outputs (`format`); they send far more document text per request than the chat
  assistant, so each request may need a longer `LLM_TIMEOUT_SECONDS`.
- `EXPERT_MODE=false` on a client-facing server hides both Advanced settings and the Technical
  details panel.
- Everything above was tested only against the fake OCR service, the fake model server and unit
  fixtures; there is **no recorded check against the live OCR service or the live model yet**, and
  the quality of the rules and the AI tools on real documents has not been measured.

### Priority 2 changes that affect going live

**Nothing is deployed yet for Priority 2.** When it is:

- **Still no new OCR service parameters.** The picture options only set the existing
  `include_crops` / `describe_pictures`; form fields, checkboxes, the comparison, LaTeX, the
  knowledge base and MathML are all built by the platform from the result the service already returns.
- New dependency `latex2mathml` (MIT, pure Python; HTML formulas): `pip install -r requirements.txt`
  again. No new settings and no new tables (`ai_tasks` gains the `compare` tool; `params.other` sits
  in the existing JSON body).
- `describe_pictures=true` and `extract_pictures=true` are now accepted with `EXPERT_MODE=false`.
  Describing pictures costs about 2 s per picture on the service, so a user who ticks it on a long,
  picture-heavy document makes the job slower (check against `OCR_REQUEST_TIMEOUT`).
- **Live evidence (synthetic form, 2026-12-14):** the live model returned checkbox glyphs inside
  Text elements: `☐ Female`, `☐ Yes`, `☒ No`, `☑ I agree to the terms`, `[x] Email [ ] Phone`. One
  ticked box came back as a `Picture` with its label alone, so a tick can be missed. The checkbox
  feature reads glyphs only.
- **Live table markup:** the `\thead{...}` fix above needs a live re-check after deploy (a
  translation and an invoice with line items).
- LaTeX: compiling the `.tex` file with pdflatex is **unverified**: no TeX is installed on the
  development machine or the server, and the compile test is skipped without pdflatex. Structure,
  escaping, allow-list and injection tests pass.
- **Deferred:** PDF/A (needs a validator; veraPDF needs Java, which is not on the server, and the
  PDF/A label must not be used without validation), OMML (Word equation) formulas, and checkbox
  detection beyond glyphs (the OCR contract has no checkbox element).
- Everything here was tested against the fake OCR service, the fake model server and unit fixtures
  only (DEVELOPMENT_LOG.md, 14 December 2026).

### Live client status

| Function | Status |
|---|---|
| `POST /ocr` with file + options, Bearer header; `mode`/`engine` omitted unless an expert set them | Implemented; tested against the fake service; connected to the real service in deployment (health reports it `ready`) |
| Timeout / connection error / status mapping, response validation | Implemented and unit-tested |
| Async jobs (`202`, `GET /ocr/jobs/{id}`) | Implemented (returns the job, polls the service); tested against the fake service; **no recorded end-to-end check against the real service yet** |
| Missing `OCR_SERVICE_URL` | Startup warning in the log; each request `503 live_service_not_configured` |
| Picture crops (`/media/...`) proxy | Implemented (with the key, PNG check, 20 MB cap); tested against the fake service; **no recorded end-to-end check against the real service yet** |
| Service `/health` probe | Implemented: reported as `ocr_service` in `/api/health` (cached a few seconds) |
| `/ocr_batch`, `/v1/models` | Not implemented |

### Day 2 changes that affect going live

- The live client now sends the **canonical MIME type** of the detected format (e.g. `image/tiff`)
  instead of whatever the browser declared.
- Advanced options are on by default in development. For a client-facing deployment set
  `APP_ENV=production` (or `EXPERT_MODE=false`) so only goals are offered.
- ~~The browser waits up to 180 s~~ (Day 3: the browser now follows `OCR_REQUEST_TIMEOUT` + 30 s
  automatically, so raising `OCR_REQUEST_TIMEOUT` for slow documents needs no frontend change).

### Day 3 changes that affect going live

- A `mock_scenario` field is rejected in live mode (`422`) instead of ignored. *(Superseded: mock
  mode and the field were removed on 2026-12-11.)*
- Responses carry `status: "completed"`; the frontend rejects a `200` without it.
- `LiveOcrClient` parses a `202` into `JobAccepted` (a malformed one is `502 invalid_ocr_response`)
  before reporting `501`, ready for polling to be added. *(Superseded: the platform now follows these
  jobs; see `GET /api/ocr/jobs/{job_id}` in §2.)*

### Unverified assumptions and open questions

- The service URL and port for the platform's environment (the README documents `:8088` on HGPU122).
- Whether the deployed instance has `OCR_SERVICE_API_KEY` set (open vs Bearer).
- The deployed `OCR_DEFAULT_MODE`. The platform does **not** send `mode`, so this service setting decides
  how every client document is read. The service's env example comments that `force_ocr` measured
  better on its textbooks; the supervisor should confirm the value for the platform's documents.
- Real-world latency for `describe_pictures=true` on multi-page documents vs the 120 s platform timeout.
- `webhook_url` is not used; the platform would need a reachable callback URL.
- Whether the service will gain a checkbox element, form fields or a language option. Since Priority 2
  the platform reads form fields and checkbox **glyphs** from the recognised text itself; a real
  checkbox element would let it also find ticks the model does not write as glyphs.
- Review page assumptions about the result (checked against `ocr-service-main/app/schemas.py` and the
  service's `pipeline.py`, and covered by fixture tests):
  - `bbox` values are 0..1 fractions of the page image, origin top-left. Boxes outside that (beyond a
    0.02 rounding tolerance), reversed or zero-sized are not drawn.
  - Pages are matched by `page_number` (zero-based), so a missing page is shown as "no data".
  - Page warnings start with `page N: ` (zero-based N); other warnings are treated as document-wide.
  - `image_url` is `/media/{job_id}/picture_N.png` with the same `job_id` as the result (the proxy
    relies on this to allow only crops of results it returned).
