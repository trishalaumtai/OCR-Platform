# Storage: documents, results and files

The platform keeps each processed document for a limited time so a user can reload the page, come
back to a result, and keep their corrections. This answers item 2 of `TECHNICAL_ADVICE.md`
("database plus file storage, owned per user, with automatic deletion and a delete button").

## Design in one paragraph

A **PostgreSQL** database (`DATABASE_URL`) holds **one nested JSON document per job** in a `JSONB`
column: no relational schema for OCR content. The uploaded file stays on disk under
`DATA_DIR/files/`. Every job belongs to a signed-in account (`owner` = `user:<user id>`); every query
is scoped to that owner. The same database holds ordinary relational tables for accounts,
sessions, rate limits, page charges and job slots: see [ACCESS_CONTROL.md](ACCESS_CONTROL.md) §7. A background poller fetches results of long documents even if the tab
is closed. A sweeper deletes everything 24 hours after upload, and **Delete** removes a document at
once.

## Setting it up

Local development (macOS, Homebrew), once:

```bash
brew install postgresql@17 && brew services start postgresql@17
psql -d postgres -c "CREATE ROLE ocr_platform LOGIN PASSWORD 'choose-one'"
psql -d postgres -c "CREATE DATABASE ocr_platform OWNER ocr_platform"
psql -d postgres -c "CREATE DATABASE ocr_platform_test OWNER ocr_platform"   # for the tests
```

Then in `backend/.env`: `DATABASE_URL=postgresql://ocr_platform:choose-one@localhost:5432/ocr_platform`.
The backend creates its tables at startup (`CREATE … IF NOT EXISTS`); there is no separate migration
step. The tests use `TEST_DATABASE_URL` (default
`postgresql://ocr_platform@localhost:5432/ocr_platform_test`) and a throwaway schema per test, dropped
at the end; they never touch the app's database.

**Moving from the earlier SQLite version:** stop the backend, then
`.venv/bin/python -m scripts.migrate_sqlite` copies accounts (same passwords), live sessions, today's
page charges and unexpired documents and batches from `DATA_DIR/platform.db`. `--dry-run` only
counts. It is safe to run twice; the SQLite file is only read.

## The tables

```sql
CREATE TABLE documents (
  id   TEXT PRIMARY KEY,
  body JSONB NOT NULL CHECK (jsonb_typeof(body) = 'object')
);
-- expression indexes on (body->>'owner', body->>'created_at'), body->>'status', body->>'expires_at',
-- body->>'result_job_id', body->>'batch_id'

CREATE TABLE batches (
  id   TEXT PRIMARY KEY,
  body JSONB NOT NULL CHECK (jsonb_typeof(body) = 'object')
);
-- index on (body->>'owner', body->>'created_at')

CREATE TABLE platform_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- documents_schema_version
```

`platform_meta` records the document format version (`SCHEMA_VERSION`, now 1). Each body also
carries `"v"`, so a future format can be read next to the old one. Old job documents without newer
fields read as `null`/0.

**Why JSONB:** the OCR result is deeply nested (pages → elements → bounding boxes, tables, formulas,
pictures, warnings) and is always read and written as a whole. `JSONB` stores it as one object, checks
that it is valid JSON, and still lets the queries and indexes reach fields inside it
(`body->>'owner'`). Two details differ from plain JSON text: key order is not kept (nothing depends
on it), and the NUL character (U+0000) cannot be stored, so it is removed from strings before saving
(`json_safe`; OCR text practically never contains it).

### One job document

```json
{
  "v": 1,
  "id": "8a1c…",                       // the platform's job id (also the row id)
  "owner": "user:5b2e…",               // the signed-in account that uploaded it
  "pages": 3,                           // pages counted by the server and charged to the daily quota
  "user_id": "5b2e…",                  // the account's id (the dispatcher's per-user cap)
  "batch_id": null,                     // or the batch it belongs to
  "status": "queued | processing | done | failed",
  "created_at": "2026-12-09T10:46:12.123456Z",
  "updated_at": "…",
  "queued_at": "…",                     // when it last entered the queue (upload or retry)
  "started_at": null,                   // when the dispatcher last started it
  "completed_at": null,
  "attempts": 0,                        // runs started so far (at most MAX_JOB_ATTEMPTS)
  "expires_at": "2026-12-10T10:46:12.123456Z",  // created_at + RETENTION_HOURS
  "goal": "text_only",
  "options": { "mode": null, "engine": null, "describe_pictures": false, "include_crops": false },
  "expert_overrides_used": false,
  "file": {
    "name": "invoice.pdf", "content_type": "application/pdf",
    "size_bytes": 10240, "detected_format": "pdf",
    "stored_as": "files/8a/8a1c…"              // relative to DATA_DIR
  },
  "service_job_id": "svc-…",          // long documents: the OCR service's own job id (internal)
  "result_job_id": "…",               // job id inside the OCR result (picture crops)
  "result": { … the OCR result, unchanged … },
  "corrections": { "0:1": "Corrected text" },  // page:element → text; the result is never edited
  "error": null                        // or { "code": "ocr_service_timeout", "detail": "…", "status": 504 }
}
```

### One batch document

```json
{
  "v": 1, "id": "c41f…", "owner": "user:5b2e…", "user_id": "5b2e…",
  "goal": "editable_copy", "planned_documents": 10, "uploads_finished": true,
  "created_at": "…", "expires_at": "…"   // moved forward with each upload, like its documents
}
```

Documents and batches stored before 11 December 2026 may still hold `simulated`, `source` and
`mock_scenario` keys from the removed mock mode; they are ignored when read and disappear with the
24 h retention.

Progress (counts, pages, size, finished) is never stored: it is computed from the batch's jobs on
every read, so it cannot drift. Deleting a batch deletes its jobs and files; the sweeper removes an
expired batch once it has no documents left.

## Rules the store enforces

| Rule | How |
|---|---|
| Users only see their own documents | Every read, write and delete filters on `body->>'owner' = %s`. Another user's job answers 404, never 403, so ids cannot be probed. |
| Expired documents are invisible at once | Every read also requires `expires_at > now`, even before the sweeper runs. |
| A finished job cannot be overwritten | `complete_job` and `fail_job` only change rows whose status is `processing` (the browser's poll and the background poller can safely race). |
| A queued job is started once | `claim_next` moves it to `processing` (only if it is still `queued`) and takes its slot in one transaction holding the `dispatcher` advisory lock; a retry only re-queues a `failed` job. |
| A document deleted during processing stays deleted | The row is gone, so the late `complete_job` changes nothing; the processing request answers `404 job_not_found` ("deleted while it was being processed"). Tested. |
| Corrections only on finished jobs | `save_corrections` requires status `done`, the owner, and not expired. |
| Partial updates are atomic | `UPDATE … SET body = body \|\| {changed fields}` in one statement. PostgreSQL re-checks the `WHERE` condition after waiting for a concurrent writer of the same row. |
| Check-then-write limits are atomic | The transaction first takes an advisory lock (`pg_advisory_xact_lock`) on what it checks: the owner (quota, queue, batch totals), the rate-limit key, or the dispatcher. Unrelated users never wait for each other. Race tests send requests at once from threads. |
| Values are data, never SQL or JSON paths | All values are bound parameters; JSON paths are constants in the code. Tested with hostile values. |
| No event-loop surprises | psycopg 3 (synchronous) with a connection pool shared by both stores (`storage/connections.py`), run through `asyncio.to_thread`. No ORM. Broken connections (PostgreSQL restarted) are replaced by the pool. |

## Identity: signed-in accounts

- Users sign in (`POST /api/auth/login`); accounts are created by an administrator with
  `python -m scripts.users`. The session cookie `ocr_session` is `HttpOnly`, `SameSite=Lax`,
  `Path=/api`, `Secure` outside development, and lasts `AUTH_SESSION_HOURS`. The `sessions` table
  stores only the token's SHA-256. Full details: [ACCESS_CONTROL.md](ACCESS_CONTROL.md).
- A job's `owner` is `user:<user id>`, so "My documents" follows the account to any browser.
- The frontend sends the cookie with `credentials: 'include'`; CORS therefore lists explicit origins
  and `allow_credentials=True`. JavaScript cannot read the cookie.
- Jobs created by the earlier anonymous-cookie version keep their old owner value (a hash). No
  account matches it, so they are unreachable and expire with the normal 24-hour deletion. Nothing
  was migrated or deleted.
- Deleting a job does not touch its page charge: the daily quota is counted in `page_charges`,
  separately from documents, and is never refunded on Delete or expiry.

## Background tasks (started in the app lifespan)

**At startup**, before anything else: every job still `processing` without a service job id is
marked `failed` (`job_not_submitted`, "interrupted by a restart"; the user can retry it). `queued`
jobs stay queued and the dispatcher starts them again. Such a job was a synchronous OCR
request inside the previous process and can never finish. Jobs with a service job id are left to
the poller, because the OCR service may still finish them. Processing never "resumes" by itself and
no result is ever invented.

**Job poller** (`services/job_poller.py`, every `JOB_POLL_INTERVAL_SECONDS` = 15 s, and once at start-up):
for every `processing` job,
- older than `OCR_SERVICE_JOB_TTL_SECONDS` (3600, the service forgets jobs after this) → `failed`,
  `job_expired_at_service`;
- no service job id (a synchronous request) older than `OCR_REQUEST_TIMEOUT` + 60 s → `failed`,
  `job_not_submitted` (the backend stopped mid-request);
- otherwise asks the service and stores the result, or the failure.

**Retention sweeper** (`services/retention.py`, once at startup, then every `SWEEPER_INTERVAL_SECONDS` = 300 s):
1. takes (selects and deletes in one transaction) every job past `expires_at` that is not still
   processing, and unlinks its file;
2. deletes stored files no job refers to once older than the retention period (e.g. after a crash
   between deleting a row and its file), and partial uploads (`incoming/*.part`) older than 1 h;
3. if anything was deleted, runs `VACUUM documents, batches`, so the space of deleted results is
   marked free and reused (PostgreSQL's autovacuum would get there later anyway).

Logs from both carry counts only, never file names or document text.

## Endpoints (all need sign-in and are scoped to the signed-in user)

| Method and path | Purpose |
|---|---|
| `POST /api/ocr/process` | Stores the upload and a `queued` job document; always `202`. |
| `POST /api/ocr/jobs/{id}/retry` | Re-queues a failed job (same file, same charge). |
| `POST/GET /api/ocr/batches`, `GET/DELETE /api/ocr/batches/{id}`, `POST …/uploads-finished` | Batches (see API_INTEGRATION.md). |
| `GET /api/ocr/jobs` | My documents, newest first, without results. |
| `GET /api/ocr/jobs/{id}` | The result with saved corrections and `expires_at` (200), or progress (202). |
| `GET /api/ocr/jobs/{id}/file` | The original file (`inline`, `no-store`, `nosniff`). |
| `PUT /api/ocr/jobs/{id}/corrections` | Replace corrections (keys `page:element`, ≤ 20,000 chars each). 204. |
| `DELETE /api/ocr/jobs/{id}` | Delete the row and the file now. Nothing is kept for recovery. |

## Settings (`backend/.env`)

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | *(required)* | `postgresql://USER:PASSWORD@HOST:5432/DATABASE`. Backend only, never logged or sent to the browser. |
| `DATABASE_SCHEMA` | `public` | Schema for all tables (the e2e backend uses `e2e`, tests a throwaway one). |
| `DATABASE_POOL_SIZE` | 10 | Most connections the backend keeps open. |
| `DATA_DIR` | `backend/data` | Uploaded files (git-ignored). |
| `RETENTION_HOURS` | 24 | Deletion time, counted from upload. |
| `SWEEPER_INTERVAL_SECONDS` / `SWEEPER_ENABLED` | 300 / true | Retention sweeper. |
| `JOB_POLL_INTERVAL_SECONDS` / `JOB_POLLER_ENABLED` | 15 / true | Background poller. |
| `OCR_SERVICE_JOB_TTL_SECONDS` | 3600 | Match the service's `OCR_JOB_TTL_SECONDS`. |

Sign-in, rate-limit, quota and job-cap settings: [ACCESS_CONTROL.md](ACCESS_CONTROL.md) §6.

## What the platform does not store

- **Picture crops** stay on the OCR service (`/var/lib/ocr-service/media` there) and are proxied to the
  owner on request. The platform's 24 h deletion cannot remove them; the OCR service's own retention
  applies. The same goes for anything else the OCR service keeps about a submitted document.
- Nothing in the browser except the language choice (`localStorage`).

## Verified (audit, 9 December 2026)

- (Before sign-in existed.) A real stop and start of `uvicorn` on an isolated `DATA_DIR`: same cookie, same job id, identical
  result and identical file bytes after the restart; an interrupted background job shows as failed.
- Another browser: `404` on the job, its file and Delete, and an empty list.
- Encoded `../` paths on the job, file and picture endpoints: `404`. The database is never served.
- Delete: the row and the file are gone; a second Delete answers `404`.
- Every mock result shape (tables, formulas, pictures, captions, warnings, 12 pages) is stored as
  one nested object and read back unchanged.
- Server log: no file names or document text.

## Deployment notes

- In deployment PostgreSQL 17 runs in its own Docker container on a private Docker network,
  published only on `127.0.0.1` of the server. The backend connects as a **non-superuser role that
  owns only its own databases**; it cannot reach other
  databases or administer the server.
- Outside development the session cookie is `Secure`: serve the platform over **HTTPS**, or
  nobody can stay signed in.
- The cookie is `SameSite=Lax`: the frontend and `/api` must be on the **same site** (e.g. one
  domain behind a reverse proxy). Different ports on `localhost` count as the same site.

## Limits and next steps

Before real client data is stored, work through the checklist in
[PRIVACY_AND_SECURITY.md §9](PRIVACY_AND_SECURITY.md#9-before-real-client-data-checklist)
(database password login, TLS, a limited database user, encryption at rest, backups).


- **One backend process.** The job queue's dispatcher, the upload gate and the process lock (a file
  lock on `DATA_DIR` plus a PostgreSQL advisory lock per schema) assume exactly one process. The
  database itself could now serve several; running several backends would also need the dispatcher
  to claim with `FOR UPDATE SKIP LOCKED` instead of one global lock, a shared upload gate, and shared
  file storage (S3-compatible) behind the same `FileStore` interface.
- **Not encrypted at rest.** Protect `DATA_DIR` and PostgreSQL's data directory with disk encryption
  and file permissions on the server. Use a strong password for the database role and, off this
  machine, TLS (`?sslmode=require` in `DATABASE_URL`).
- **Deleted data on disk.** A deleted row stays in PostgreSQL's data files (and its write-ahead log)
  until it is vacuumed and overwritten; the sweeper vacuums after each deletion, but the bytes are not
  wiped. Disk encryption covers this.
- **Backups** of `DATA_DIR` or the database (e.g. `pg_dump`) would keep documents past their deletion
  time; exclude them or keep backups shorter than the retention period.
- **Accounts are local** to this database (no SSO, no e-mail password reset); see ACCESS_CONTROL.md.
