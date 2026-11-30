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

### `GET /api/health`

```json
{"status": "ok", "service": "OCR Platform", "version": "0.1.0", "environment": "development",
 "ocr_mode": "mock", "live_service_configured": false, "live_service_auth_configured": false}
```

Never includes the service URL or key, only whether they are set. Does not contact the OCR service.

### `GET /api/ocr/options`

Supported extensions, `max_upload_mb`, allowed `modes` and `engines`, default options, and (mock mode
only) the list of `mock_scenarios` with labels and descriptions. Used to build the upload form.

### `POST /api/ocr/process`

`multipart/form-data`:

| Field | Default | Notes |
|---|---|---|
| `document` | required | One file, same formats as the service |
| `mode` | `auto` | Forwarded as `?mode=` |
| `engine` | `auto` | Forwarded as `?engine=` |
| `describe_pictures` | `true` | Forwarded |
| `include_crops` | `false` | Forwarded |
| `mock_scenario` | `standard` | Mock mode only: `standard`, `multi_page`, `table`, `formula`, `pictures`, `quality_warnings`, `empty`, `failure`. Ignored in live mode |

`200` → `ProcessDocumentResponse`:

```json
{
  "source": "mock" | "live",
  "simulated": true | false,
  "notice": "..." | null,
  "mock_scenario": "table" | null,
  "uploaded_file": {"filename": "scan.pdf", "content_type": "application/pdf", "size_bytes": 1234, "detected_format": "pdf"},
  "options": {"mode": "auto", "engine": "auto", "describe_pictures": true, "include_crops": false},
  "result": { /* OcrResult, exactly as in §1.4 */ }
}
```

Errors: `{"error": {"code", "message", "simulated"}}`.

| Status | `code` | Cause |
|---|---|---|
| 413 | `file_too_large` | Over `MAX_UPLOAD_MB` (or rejected by the service as too large) |
| 422 | `unsupported_file_type` | Extension not accepted |
| 422 | `empty_file` | Zero bytes |
| 422 | `file_content_mismatch` | File content does not match its extension |
| 422 | `invalid_request` | Missing file or invalid option value |
| 422 | `ocr_service_rejected_document` | Live: the service returned 422 (e.g. undecodable) |
| 501 | `async_job_not_supported` | Live: the service returned a `202` job handle (not handled yet) |
| 502 | `ocr_service_failed` | Service 5xx (in mock mode: the `failure` scenario, with `simulated: true`) |
| 502 | `ocr_service_auth_failed` | Service returned 401/403: the platform's key is wrong |
| 502 | `invalid_ocr_response` | Service reply does not match the contract |
| 503 | `live_service_not_configured` | `OCR_MOCK_MODE=false` but `OCR_SERVICE_URL` is empty |
| 503 | `ocr_service_unreachable` | Connection to the service failed |
| 504 | `ocr_service_timeout` | No reply within `OCR_REQUEST_TIMEOUT`, or the service returned 504 |

---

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

- Fixtures are validated by the tests: each must round-trip through the Pydantic `OcrResult` model with
  no missing or unknown fields, have bboxes in 0..1, and have `confidence` only on `nemoretriever-ocr` elements.
- Mock results are always labelled `simulated: true` and keep their own `document_name`.
- Mock `image_url` values point at `/media/...` paths that do not exist; nothing serves them yet.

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

### Live client status

| Function | Status |
|---|---|
| `POST /ocr` with file + options, Bearer header | Implemented; unit-tested against a fake transport; **not yet run against the real service** |
| Timeout / connection error / status mapping, response validation | Implemented and unit-tested |
| Async jobs (`202`, `GET /ocr/jobs/{id}`) | **Placeholder**: returns `501 async_job_not_supported` |
| Picture crops (`/media/...`) proxy | Not implemented |
| `/ocr_batch`, `/v1/models`, service `/health` probe | Not implemented |

### Unverified assumptions and open questions

- The service URL and port for the platform's environment (the README documents `:8088` on HGPU122).
- Whether the deployed instance has `OCR_SERVICE_API_KEY` set (open vs Bearer).
- The deployed `OCR_DEFAULT_MODE`. The platform always sends `mode` explicitly (default `auto`), so the
  service default is never used. The service's env example comments that `force_ocr` measured better.
- Real-world latency for `describe_pictures=true` on multi-page documents vs the 120 s platform timeout.
- `webhook_url` is not used; the platform would need a reachable callback URL.
- Whether the platform should send `engine` at all, or leave engine choice to the service.
