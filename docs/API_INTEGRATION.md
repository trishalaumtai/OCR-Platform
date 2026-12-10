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
header: `{"error": {"code", "message", "simulated", "details"?}}`.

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

Every `429` has `details.retry_after_seconds` equal to `Retry-After`.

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
 "ocr_mode": "mock", "live_service_configured": false, "live_service_auth_configured": false}
```

Never includes the service URL or key, only whether they are set. Does not contact the OCR service.

### `GET /api/ocr/options`

Supported extensions, `max_upload_mb`, the `goals` (id, label, description, `result_view`,
`export_formats`, and the goal's `describe_pictures`/`include_crops`) and `default_goal`, `expert_mode`,
the allowed `modes` and `engines` (empty unless Advanced settings are enabled), and the `mock_scenarios`
(empty unless mock mode and `APP_ENV=development`), `processing_timeout_seconds` (the backend's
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
| `goal` | `editable_copy` | `editable_copy`, `text_only`, `tables`, `accessible`. The platform turns it into service options (table below) |
| `batch_id` | — | Adds the document to a batch made with `POST /api/ocr/batches`. The batch's goal (and mock scenario) is used; the batch limits are checked in the same transaction |
| `mock_scenario` | `standard` | Mock mode with `APP_ENV=development` only: `standard`, `multi_page`, `table`, `formula`, `pictures`, `quality_warnings`, `empty`, `failure`, `long_document`. Otherwise `422 mock_scenario_unavailable` (since Day 3; it used to be ignored) |
| `mode`, `engine`, `describe_pictures`, `include_crops` | — | **Advanced settings.** Accepted when enabled (`APP_ENV=development` by default, or `EXPERT_MODE=true`); otherwise `422 expert_options_disabled`. Override the goal's choice. Values exactly as the service's: `mode` ∈ `auto`, `force_ocr`, `text_layer`; `engine` ∈ `auto`, `nemotron-parse`, `nemoretriever-ocr` |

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

What is **not** checked: whether the document actually decodes (a password-protected or truncated PDF
can pass). The OCR service decodes it and answers `422` (mapped to `ocr_service_rejected_document`).
The frontend preview warns about password-protected and damaged PDFs before upload.

The frontend repeats the extension, empty, size and magic-byte checks for instant feedback
(`frontend/src/utils/fileValidation.ts`); the backend never relies on them.

How a goal becomes service options (`backend/app/services/processing_policy.py`):

| Goal | `describe_pictures` | `include_crops` | `mode` / `engine` |
|---|---|---|---|
| `editable_copy` | false | true | not sent: the service's configured defaults apply |
| `text_only` | false | false | not sent |
| `tables` | false | false | not sent |
| `accessible` | true | true | not sent |

**Always `202`** (since the batch work): the job is stored as `queued` before any processing, and
the answer is `ProcessingJobResponse`
`{"status": "queued", "job_id", "source", "simulated", "poll_url": "/api/ocr/jobs/{job_id}", "batch_id"}`.
Poll `poll_url`; when the job is done it answers `200` with the `ProcessDocumentResponse` below:

```json
{
  "status": "completed",
  "source": "mock" | "live",
  "simulated": true | false,
  "notice": "..." | null,
  "mock_scenario": "table" | null,
  "goal": "tables",
  "options": {"mode": null, "engine": null, "describe_pictures": false, "include_crops": false},
  "expert_overrides_used": false,
  "uploaded_file": {"filename": "scan.pdf", "content_type": "application/pdf", "size_bytes": 1234, "detected_format": "pdf"},
  "result": { /* OcrResult, exactly as in §1.4 */ }
}
```

Errors: `{"error": {"code", "message", "simulated"}}`. File and limit errors come from the upload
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
| 422 | `expert_options_disabled` | `mode`/`engine`/picture options sent while Advanced settings are disabled |
| 422 | `mock_scenario_unavailable` | `mock_scenario` sent while scenarios are unavailable (live mode, or not `APP_ENV=development`) |
| 422 | `ocr_service_rejected_document` | Live: the service returned 422 (e.g. undecodable) |
| 502 | `ocr_service_failed` | Service 5xx (in mock mode: the `failure` scenario, with `simulated: true`) |
| 502 | `ocr_service_auth_failed` | Service returned 401/403: the platform's key is wrong |
| 502 | `invalid_ocr_response` | Service reply does not match the contract |
| 503 | `live_service_not_configured` | `OCR_MOCK_MODE=false` but `OCR_SERVICE_URL` is empty |
| 503 | `ocr_service_unreachable` | Connection to the service failed |
| 504 | `ocr_service_timeout` | No reply within `OCR_REQUEST_TIMEOUT`, or the service returned 504 |
| 500 | `internal_error` | Unexpected server error; details are logged, never returned |

Client-side errors (no HTTP status from the backend): `network_error` (backend unreachable), `timeout`
(no answer within `processing_timeout_seconds` + 30 s, or `VITE_PROCESS_TIMEOUT_SECONDS` if set) and
`invalid_response` (a `200` whose body is not a `ProcessDocumentResponse`, e.g. no `status: "completed"`).

**Long documents:** when the OCR service queues the document itself (PDFs over 10 pages; the
`long_document` mock scenario) the platform job stays `running` and the job poller follows the
service job.

Every result (`200` or finished job) now also has `job_id` (the platform's id for the stored
document), `corrections` (saved corrections, `{}` at first) and `expires_at` (ISO 8601, UTC).

### `GET /api/ocr/jobs`

My documents, newest first: `[{job_id, filename, detected_format, size_bytes, goal, status
("queued"|"processing"|"done"|"failed"), simulated, created_at, expires_at, pages, batch_id,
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

### `DELETE /api/ocr/jobs/{job_id}`

Deletes the job document (result and corrections) and the stored file at once:
`200 {"status": "deleted", "job_id"}`. `404 job_not_found` if it does not exist or is not yours.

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
| `POST /api/ocr/batches` | Body `{"goal", "planned_documents", "mock_scenario"?}` → `201 BatchSummary`. More than `MAX_FILES_PER_BATCH` planned → `422 batch_limit_exceeded` |
| `POST /api/ocr/process` with form field `batch_id` | Adds one document (as above). Limits are checked against what the batch already holds |
| `POST /api/ocr/batches/{id}/uploads-finished` | The browser has sent everything it will send (some files may have been refused) → `BatchSummary` |
| `GET /api/ocr/batches` | My batches, newest first → `[BatchSummary]` |
| `GET /api/ocr/batches/{id}` | `BatchDetail` = `BatchSummary` + `items` (`StoredDocument[]`, no results). Cheap enough to poll every 2 s |
| `DELETE /api/ocr/batches/{id}` | Deletes the batch and every document (queued ones get their pages back) → `{"status": "deleted", "job_id": "<batch id>"}` |

`BatchSummary`: `{batch_id, goal, planned_documents, documents, pages, size_bytes,
counts: {queued, processing, done, failed}, finished, simulated, created_at, expires_at}`.
`finished` is true when done + failed reaches `planned_documents` (or the documents really uploaded,
after `uploads-finished`). Unknown, deleted, expired or someone else's batch → `404 batch_not_found`.
A batch expires with its documents (`RETENTION_HOURS` after its last upload).

### `GET /api/ocr/media/{job_id}/{filename}`

A picture crop (`image/png`) for an `image_url` of the form `/media/{job_id}/picture_N.png`. Live: fetched
from `{OCR_SERVICE_URL}/media/...` with the platform's key. Mock: a striped placeholder (header
`X-Simulated: true`). Only for results this platform returned to the same session; other ids or names give `404
media_not_found` (or `422` for a malformed name). A non-PNG or oversized reply from the service is
`502 invalid_ocr_response`.

#### How the frontend handles responses

- `202`: the browser polls the job (single upload) or opens the batch page `/batches/{batch_id}`.
- `200` from the poll with a valid body: becomes the current document; the review page opens at `/review/{job_id}`. `simulated: true` shows the
  "Simulated result" banner and the scenario name.
- Errors: shown on the upload page. Network, timeout, invalid response and 5xx offer **Try again**;
  file problems (4xx) ask for a different file. A failed run never leaves an old result on screen.
- The mock `failure` scenario arrives as a normal `502` with `simulated: true` and is titled
  "Simulated processing failure".

---

### `GET /api/assistant/status`

```json
{"enabled": true, "available": true, "mode": "live", "provider": "ollama", "model": "qwen3:4b-instruct",
 "mock": false, "reason": null, "max_message_chars": 2000, "max_context_chars": 12000,
 "model_location": "platform_server"}
```

`mode` is `disabled`, `mock` or `live`. When not available, `reason` is one of `assistant_disabled`,
`assistant_not_configured` (no `LLM_MODEL`), `assistant_unreachable`, `assistant_model_missing`. In live
mode this calls Ollama's `GET /api/tags`. Never includes `LLM_BASE_URL` or `LLM_API_KEY`.
`model_location` tells the consent text where shared document text would go: `mock` (nowhere),
`platform_server` (`LLM_BASE_URL` is this machine: `localhost`/loopback) or `other_server`.

### `POST /api/assistant/chat`

JSON body (unknown fields are rejected with `422`, so the browser cannot choose the model, server,
key or system prompt):

```json
{"message": "What is the invoice total?", "language": "en",
 "history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}],
 "include_document_context": true, "document_context": "INVOICE 2291\nJumlah Bayaran RM 4,500",
 "document_is_simulated": false}
```

| Field | Rules |
|---|---|
| `message` | Required, not blank, at most `LLM_MAX_MESSAGE_CHARS` (else `422 message_too_long`; hard cap 8000) |
| `language` | `en` or `ms` (default `en`); the reply language unless the user asks otherwise |
| `history` | Up to 50 turns (hard cap); roles `user`/`assistant` only; the backend keeps the last `LLM_MAX_HISTORY_MESSAGES` |
| `include_document_context` / `document_context` | Document text is used only when the flag is true **and** text is sent; cut to `LLM_MAX_CONTEXT_CHARS` (hard cap 200 000, else `422`) |
| `document_is_simulated` | Marks the text as mock sample data in the prompt |

Response:

```json
{"reply": "The invoice total is RM 4,500.", "language": "en", "mode": "live", "provider": "ollama",
 "model": "qwen3:4b-instruct", "mock": false, "document_context_used": true, "document_context_truncated": false}
```

Errors use the usual shape. Codes: `assistant_disabled` (503), `assistant_not_configured` (503),
`assistant_unreachable` (503), `assistant_model_missing` (503), `assistant_timeout` (504),
`assistant_failed` (502), `assistant_invalid_response` (502), `message_too_long` / `invalid_request`
(422). A live failure is never answered with mock text.

## 3. Mock mode

- Enabled by default (`OCR_MOCK_MODE=true`). Makes no network requests.
- Returns one of eight synthetic fixtures in `backend/app/mocks/fixtures/`:

| Scenario | Fixture | Demonstrates |
|---|---|---|
| `standard` | `standard_text.json` | Title, headers, text, remapped `List-item`/`Page-footer` |
| `multi_page` | `multi_page.json` | 3-page PDF, text layer, `ocr_source: text_layer` |
| `table` | `table.json` | Caption + LaTeX `tabular` |
| `formula` | `formula.json` | LaTeX formulas |
| `pictures` | `pictures.json` | Pictures with descriptions, crop URLs, a failed caption + warning |
| `quality_warnings` | `quality_warnings.json` | Fallback engine with confidences, trimmed page, truncated table, `review` quality |
| `empty` | `empty.json` | `empty` page and a fragmented text-layer page |
| `failure` | `failure.json` | Service `502` with a `detail` message |
| `long_document` | `long_document.json` | 12 pages processed as a background job: `202`, then queued → running → done over `OCR_MOCK_JOB_SECONDS` (default 4 s) |

- Fixtures are validated by the tests: each must round-trip through the Pydantic `OcrResult` model with
  no missing or unknown fields, have bboxes in 0..1, and have `confidence` only on `nemoretriever-ocr` elements.
- Mock results are always labelled `simulated: true` and keep their own `document_name`.
- The picture options are applied to fixtures as the real service would: without picture descriptions,
  `description` is `""` and caption-failure warnings are dropped; without crops, `image_url` is `null`.
  `mode` and `engine` are not simulated.
- The scenario picker is only available with `APP_ENV=development`; otherwise `standard` is always returned.
  In live mode the picker is hidden (the backend lists no scenarios) and a `mock_scenario` field is
  rejected with `422 mock_scenario_unavailable`, so live mode can never serve fixture data.
- **No network in mock mode:** `OCR_MOCK_MODE=true` builds only the `MockOcrClient`, which never imports
  or calls HTTP code. A test runs every scenario with `OCR_SERVICE_URL` and a key configured while
  recording all HTTP and socket connections, and expects none (with a control test proving the
  recorder does catch live mode's request).
- `OCR_MOCK_DELAY_SECONDS` (default 0.8 s) makes the loading state visible; the tests set it to 0.
- The uploaded file is still fully validated in mock mode, so upload errors behave exactly as in live mode.
- Mock `image_url` values point at `/media/...` paths; the platform's media route answers them with a
  striped placeholder image (mock results have no real crops).

---

## 4. Going live (for the supervisor)

1. In `backend/.env` set:

   ```env
   OCR_MOCK_MODE=false
   OCR_SERVICE_URL=http://<service-host>:8088
   OCR_SERVICE_API_KEY=<one of the service's keys, or empty if the service is open>
   OCR_REQUEST_TIMEOUT=120
   ```

2. Restart the backend. `GET /api/health` should show `"ocr_mode": "live"` and
   `"live_service_configured": true`, and the header badge changes to **Live OCR**.
3. Upload a small synthetic document (≤ 10 pages so the service answers synchronously).

### Handover checklist (end of Week 1)

What the supervisor needs to provide or decide; nothing else in the platform has to change.

| # | Item | Where | Notes |
|---|---|---|---|
| 1 | Service base URL | `OCR_SERVICE_URL` in `backend/.env` | Without the `/ocr` path, no trailing slash, e.g. `http://ocr-host:8088` |
| 2 | API key (if the service has `OCR_SERVICE_API_KEY` set) | `OCR_SERVICE_API_KEY` in `backend/.env` | Sent only as `Authorization: Bearer <key>` from the backend. Never in the frontend, never in a `VITE_*` variable, never committed (`.env` is git-ignored; only `.env.example` with empty values is tracked) |
| 3 | Switch to live | `OCR_MOCK_MODE=false` | Restart the backend; health shows `"ocr_mode": "live"` |
| 4 | Timeout | `OCR_REQUEST_TIMEOUT` (default 120 s) | The browser automatically waits this + 30 s |
| 5 | Browser origin(s) of the deployed frontend | `CORS_ORIGINS` | Comma-separated, e.g. `https://ocr.example.com` |
| 6 | Frontend API URL | `VITE_API_BASE_URL` in `frontend/.env.local` (build time) | Default `http://localhost:8000/api` |
| 7 | Client-facing deployment | `APP_ENV=production` (or `EXPERT_MODE=false`) | Hides Advanced settings, the mock scenario picker and Technical details |
| 8 | Confirm open questions | Below | `OCR_DEFAULT_MODE`, bbox convention, crops, async jobs |

The live adapter is `backend/app/services/live_ocr.py` (`LiveOcrClient`). It is the only file that
talks to the service; it receives everything through `Settings` (`backend/app/config.py`), so no code
edit is needed to point it at a different host or key.

### Mock/live switching behaviour

| `OCR_MOCK_MODE` | `OCR_SERVICE_URL` | Result |
|---|---|---|
| `true` (default) | anything | `MockOcrClient` only. No network requests at all (enforced by tests). Every result has `simulated: true`, a notice, and the UI shows **Mock mode · simulated OCR**; exported files end in `-simulated` |
| `false` | set | `LiveOcrClient` calls `POST {OCR_SERVICE_URL}/ocr`. `simulated: false`, header badge **Live OCR**. `mock_scenario` is rejected (`422`) |
| `false` | empty | Backend starts with a warning; every processing request fails with `503 live_service_not_configured`. **Never falls back to mock data** |

The mode is read once at startup; changing it needs a backend restart. The frontend asks the backend
(`/api/health`, `/api/ocr/options`) and never decides the mode itself.

### What review, correction and export expect from a live result

Nothing new on the wire: Day 5 features run in the browser on the `OcrResult` the backend already
returns (contract v2.3, unchanged). They rely on:

- `pages[].page_number` (zero-based) and the order of `elements` on a page: corrections are keyed by
  `page_number:element index`, so the result must not be re-ordered after it is shown (it is not).
- `Table.text` as a LaTeX `tabular`: simple tables become editable grids and CSV; tables with
  `\multicolumn`/`\multirow` stay as source (still correctable as text, kept in Markdown/JSON, not in CSV).
- `Formula.text` as LaTeX (corrected as source; exported as `$$...$$` in Markdown).
- The JSON export's `result` keeps the contract shape, so a later backend DOCX/XLSX export can accept it
  as input unchanged.

### AI assistant (independent of the OCR service)

The assistant uses its own model server, configured with `LLM_*` variables (README, "Environment
configuration"). Going live with the OCR service does not change it, and `OCR_MOCK_MODE` does not
affect it. For a shared deployment: run Ollama (or another server behind a new adapter) where only the
backend can reach it, set `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY` only if a proxy requires one.
Do not expose Ollama's port to browsers.

### Day 5 changes that affect going live

- None on the backend or the API. Correction and TXT/Markdown/CSV/JSON export are client-side.
- Technical details (raw JSON) on the review page now follows expert mode like Advanced settings.

### Live client status

| Function | Status |
|---|---|
| `POST /ocr` with file + options, Bearer header; `mode`/`engine` omitted unless an expert set them | Implemented; unit-tested against a fake transport; **not yet run against the real service** |
| Timeout / connection error / status mapping, response validation | Implemented and unit-tested |
| Async jobs (`202`, `GET /ocr/jobs/{id}`) | Implemented (returns the job, polls the service); unit-tested against a fake service; **not yet run against the real service** |
| Missing `OCR_SERVICE_URL` in live mode | Startup warning in the log; each request `503 live_service_not_configured` |
| Picture crops (`/media/...`) proxy | Implemented (with the key, PNG check, 20 MB cap); unit-tested against a fake service; **not yet run against the real service** |
| `/ocr_batch`, `/v1/models`, service `/health` probe | Not implemented |

### Day 2 changes that affect going live

- The live client now sends the **canonical MIME type** of the detected format (e.g. `image/tiff`)
  instead of whatever the browser declared.
- Advanced options are on by default in development. For a client-facing deployment set
  `APP_ENV=production` (or `EXPERT_MODE=false`) so only goals are offered.
- ~~The browser waits up to 180 s~~ (Day 3: the browser now follows `OCR_REQUEST_TIMEOUT` + 30 s
  automatically, so raising `OCR_REQUEST_TIMEOUT` for slow documents needs no frontend change).

### Day 3 changes that affect going live

- A `mock_scenario` field is rejected in live mode (`422`) instead of ignored.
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
- Whether the service will gain form fields, checkboxes or a language option; the goals would then be extended.
- Review page assumptions about the result (checked against `ocr-service-main/app/schemas.py` and the
  service's `pipeline.py`, and covered by fixture tests):
  - `bbox` values are 0..1 fractions of the page image, origin top-left. Boxes outside that (beyond a
    0.02 rounding tolerance), reversed or zero-sized are not drawn.
  - Pages are matched by `page_number` (zero-based), so a missing page is shown as "no data".
  - Page warnings start with `page N: ` (zero-based N); other warnings are treated as document-wide.
  - `image_url` is `/media/{job_id}/picture_N.png` with the same `job_id` as the result (the proxy
    relies on this to allow only crops of results it returned).
