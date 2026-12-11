# OCR Platform: technical advice (7 Dec 2026)

Reviewed: the intern's repo (backend about 2,000 lines, frontend about 4,200, tests pass: 216 backend, 171 frontend).
The design is sound: goal-based, the browser never talks to the OCR service, the service key stays on the backend, and the picture proxy only serves results the platform itself returned.

## What I verified for integration
- The platform's copy of the service's result format matches the service's own `schemas.py` field for field (BBox, PageTrim, Element, Page, OcrResult, JobAccepted, SingleJobStatus: no differences).
- The key is accepted by hgpu122, but hgpu122's own OCR service reports **degraded**: it cannot reach its six models. The service on bgpu126 reaches the same models and reports all ready, so the fault is in hgpu122's service setup, not necessarily the models. The platform now points at the bgpu126 service (needs that service's key in `backend/.env`).

## Added by me (in the clone, not committed)
- `GET /api/health` now has `ocr_service`: `ready`, `degraded`, `unreachable` or `not_checked` (probe of the service's public `/health`, 3 s timeout, cached 10 s). Two new tests.
- `backend/scripts/smoke_live.py`: checks the connection and runs files through the live path, never prints the key.
- The frontend type has the new optional field.

## Must fix before public use (priority order)
1. **No sign-in, rate limit or quota.** Anyone can use the GPUs without limit. Add per-user keys or sign-in, per-IP and per-user rate limits, a daily page quota and a cap on simultaneous jobs.
2. **Nothing is stored.** Jobs and results sit in memory in one process (`JobRegistry`, 200 jobs, 6 h), and the result lives in the browser tab. A restart loses every job and a refresh loses the result. Use a database (SQLite is enough to start) plus file storage, owned per user, with automatic deletion (for example 24 h) and a delete button.
3. **TTL mismatch.** The platform keeps a job for 6 h, the service drops it after 1 h (`OCR_JOB_TTL_SECONDS=3600`). Fetch and store the result as soon as the job is done.
4. **Privacy.** Uploads and extracted text are personal data. Need a notice, a retention rule, HTTPS, no document text or file names in logs, and the assistant's "send document text" option kept off by default (it already is).
5. **Upload handling.** The whole file (up to 100 MB) is read into memory per request, so a few simultaneous uploads can exhaust memory. Stream to disk, lower the public limit (for example 25 MB and 50 pages), check pixel count of images and page count of PDFs before sending on.
6. **Service down.** Show a banner and disable upload when `ocr_service` is not `ready` (frontend change using the new field), and queue or retry instead of returning an error.
7. **One code path for time.** Today a small file waits up to 120 s synchronously, and a long PDF becomes a job. Use jobs for everything beyond a page or two (`async=true`), so there is one flow to test and no browser timeouts.
8. **Single process only.** Do not run several workers until job state is in the database (item 2).

## Product gaps (your goal: any document, any output)
9. **"Tell us what you want" box.** Today four fixed goals. Free text needs a second stage: read the OCR text, then pull the named fields into JSON against a schema, validate it, and highlight the source box. The local 4B-class model (Gemma 4 E4B) is too small to trust for numbers: use a larger model and always show where each value came from.
10. **Excel.** The goal policy lists xlsx for tables, but only CSV is built. Add real `.xlsx`.
11. **Language.** Do not ask the user. The service wrapper now decides (Malay or official prompt), so the platform needs nothing. Later, an optional "language" hint can be passed down.
12. **Handwriting.** Not supported yet. Show a plain warning, and use the page `quality` and `trimmed` flags to mark pages that need checking, so unreliable pages are never presented as clean.
13. **Large exports.** Word and searchable PDF are built in the browser: fine for small files, heavy for 100 pages. Move long-document export to the backend.

## Engineering
14. Pin dependencies (ranges only today, no lock file) and add CI that runs both test suites.
15. Add a contract test that compares the platform's schema with the service's (I did this by hand today, so it can be automated).
16. Add request IDs, structured logs and an alert when the service is unreachable.
17. Production settings: `APP_ENV=production` (hides advanced settings), reverse proxy with HTTPS, CORS set to the real domain only.

## Suggested split
- **Intern:** items 6 (banner), 10, 12, 13, 14, 17, and the free-text box interface.
- **Us:** items 1 to 5, 7 and 8 (they change how the backend stores and schedules work), 9 (model side), 15, 16.
