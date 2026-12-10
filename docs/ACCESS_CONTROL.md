# Access control: sign-in, rate limits, daily page quota, active-job caps

Before this change, anyone who could reach the platform could send unlimited work to the GPUs.
Every OCR request now needs a signed-in account. Each account has a per-minute rate limit, a daily
page quota and a limit on simultaneous jobs, and each client IP has its own rate limit. All of this
is enforced by the backend. The frontend only displays what the server reports; it never decides.

Code: `backend/app/services/identity.py` (sign-in, sessions, client IP, origin check),
`backend/app/services/limits.py` (limits and refusals), `backend/app/services/page_count.py`,
`backend/app/storage/accounts.py` (tables and atomic reservations), `backend/app/routes/auth.py`,
`backend/scripts/users.py`. Tests: `backend/tests/test_access_control.py`.

> **All numeric limits below are illustrative prototype defaults.** They need the supervisor's
> approval before real use (see "Open decisions").

## 1. Accounts and sign-in

- **No public sign-up.** An administrator creates accounts on the server:

  ```bash
  cd backend
  .venv/bin/python -m scripts.users create alice            # asks for the password twice
  printf '%s\n' "$PW" | .venv/bin/python -m scripts.users create alice --password-stdin
  .venv/bin/python -m scripts.users set-password alice      # also signs alice out everywhere
  .venv/bin/python -m scripts.users disable alice           # refused at once, sessions deleted
  .venv/bin/python -m scripts.users enable alice
  .venv/bin/python -m scripts.users list
  ```

  Add `--data-dir PATH` to use a `DATA_DIR` other than the one in `backend/.env`. Usernames are 3–64
  characters (`A–Z a–z 0–9 . _ @ -`) and case-insensitive. Passwords must be at least 10 characters.
- **Passwords** are stored only as **Argon2id** hashes (`argon2-cffi`, library defaults). They are
  rehashed on sign-in if the parameters change. Passwords and hashes are never logged.
- **Sign-in** (`POST /api/auth/login`, JSON `{username, password}`):
  - A wrong password and an unknown user get the same `401 login_failed`. Unknown users are checked
    against a dummy hash, so both take the same time.
  - Signing in ends any session the browser already had (session rotation).
- **Sessions** are server-side rows. The cookie `ocr_session` holds 32 random bytes:
  - flags: `HttpOnly`, `SameSite=Lax`, `Path=/api`, and `Secure` whenever `APP_ENV` is not
    `development`;
  - lifetime: `AUTH_SESSION_HOURS`;
  - the database stores only the token's SHA-256, never the token.

  `POST /api/auth/logout` deletes the session. Disabling a user or changing their password deletes
  all of their sessions.
- **Protected routes.** Every route except `GET /api/health` and `GET /api/ocr/options` needs a
  session. This covers process, jobs, files, media, corrections, delete, the assistant and usage. No
  session gives `401 auth_required`; a disabled account gives `403 account_disabled`.
- **Ownership.** A job's owner is `user:<user id>`. Every query filters by owner, so another user's
  job id gives `404`, exactly like a job that doesn't exist. Jobs from the earlier anonymous-cookie
  version keep their old owner value; nobody can reach them, and the 24-hour sweeper deletes them as
  usual. Nothing was migrated or deleted.
- **Cross-site requests.** POST, PUT and DELETE requests whose `Origin` is neither the backend itself
  nor listed in `CORS_ORIGINS` get `403 origin_not_allowed`. This is in addition to
  `SameSite=Lax`.

## 2. Rate limits

Each limit is a sliding one-minute window. Events are stored in PostgreSQL (`rate_events`), so the
limits survive a restart and apply across all workers that share the database. There are no
in-memory counters.

| Key | Applies to | Setting | Code when exceeded |
| --- | --- | --- | --- |
| `ocr-ip:<ip>` | `POST /api/ocr/process`, per client IP (all users) | `OCR_IP_RATE_LIMIT_PER_MINUTE` | `ip_rate_limited` |
| `ocr-user:<id>` | the same route, per user (all IPs) | `OCR_USER_RATE_LIMIT_PER_MINUTE` | `user_rate_limited` |
| `login-ip:<ip>` and `login-user:<name>` | `POST /api/auth/login`, counting every attempt | `LOGIN_RATE_LIMIT_PER_MINUTE` | `login_rate_limited` |
| `assistant-user:<id>` | `POST /api/assistant/chat` | `ASSISTANT_RATE_LIMIT_PER_MINUTE` | `assistant_rate_limited` |

The assistant uses the local LLM, not the OCR GPUs. It therefore has its own limit and never uses up
OCR pages.

**Client IP.**
- By default the client IP is the address of the direct TCP peer, and `X-Forwarded-For` is ignored.
  A client cannot get a fresh IP limit by forging that header.
- If the platform runs behind a reverse proxy, list the proxy's address in `TRUSTED_PROXY_IPS`
  (comma-separated IPs or CIDRs). Requests from those peers have `X-Forwarded-For` read from right to
  left, skipping trusted hops; the first untrusted address is the client.
- Start uvicorn with `--no-proxy-headers`, otherwise uvicorn rewrites the peer address itself before
  the app sees it:

  ```bash
  .venv/bin/python -m uvicorn app.main:app --port 8000 --no-proxy-headers
  ```

## 3. Daily page quota

- **What is counted.** The server counts the pages of the uploaded file itself. Page counts sent by
  the client are ignored.
  - PDF: pypdf. An encrypted PDF is tried with an empty password and refused if that doesn't open it.
  - TIFF: one page per image directory, with guards against loops and out-of-range offsets.
  - PNG, JPEG and other images: one page.

  If the count cannot be determined, or exceeds 10,000 pages, the upload is refused with
  `422 page_count_unknown` before anything is reserved.
- **Limit.** `OCR_DAILY_PAGE_QUOTA` pages per user per **UTC day**. The day resets at 00:00 UTC
  (08:00 in Malaysia). A document that would take the user over the limit is refused as a whole with
  `429 daily_page_quota_exceeded`. The details include `limit`, `used`, `requested`, `remaining`,
  `resets_at` and `retry_after_seconds`, and `Retry-After` is the time left until midnight UTC.
- **Atomic.** The quota check, the page charge (`page_charges`), the slot and the job document are
  written in one transaction that first takes the user's advisory lock (`owner:<owner>`). Two
  parallel requests can never both take the last pages. The race tests send both requests at once
  from threads.
- **Never refunded** when a job is deleted, expires or fails after it was sent to the service. The
  GPU work has already happened. The single refund case is in §5.
- `GET /api/account/usage` returns `daily_page_limit`, `pages_used`, `pages_remaining`, `resets_at`,
  `active_jobs` and `active_job_limit`. The UI shows these as the "N / M pages today" chip and the
  line under the Process button.

## 4. Active-job caps and the queue

Every accepted document is **queued** (`202`, status `queued`). The caps decide when it *starts*,
not whether it is accepted. The dispatcher (`services/dispatcher.py`, see ARCHITECTURE §5.13) starts
the oldest queued document whose owner is under the per-user cap, while the global cap has room.

- **Per user.** At most `MAX_CONCURRENT_JOBS_PER_USER` (alias `OCR_MAX_ACTIVE_JOBS_PER_USER`,
  default 2) of a user's documents run at once. The rest wait in the queue.
- **Global.** `OCR_MAX_ACTIVE_JOBS_GLOBAL` (default 4) caps running documents across all users.
  Blank means no global cap.
- **Queue length.** `MAX_QUEUED_JOBS_PER_USER` (default 20) queued documents per user. One more is
  refused with `429 queue_full`.
- **Slots.** A slot (`job_slots`) is taken when the dispatcher starts a document, not at upload. It
  is held until the upstream job has **really** ended, not just until the browser stops waiting:
  - Finished or failed with a clear answer: released, and the dispatcher starts the next document.
  - Background (service) job: released when the job is done or has failed. This is noticed by the
    job poller, or by the user's own poll of `GET /api/ocr/jobs/{id}`.
  - Deleted while it runs: **kept**, because the GPU is still busy. It still counts toward the
    user's cap. For a service job the poller asks the service whether it has ended, and gives up
    after `OCR_SERVICE_JOB_TTL_SECONDS`.
  - Timed out, or interrupted by a backend restart: **kept** until `OCR_REQUEST_TIMEOUT + 60 s`
    after it started, because the service may still be working on it. Such a slot counts toward
    the **global** cap only, so the user's other documents can continue.
  - Restart: slots live in the database and are freed by the same rules as above.

## 5. Order of checks, and when pages come back

For `POST /api/ocr/process` the checks run in this order:

0. (middleware) declared size over the batch/file limit → `413`; more than
   `MAX_CONCURRENT_UPLOADS` uploads at once from one session → `429 too_many_uploads`;
1. signed in;
2. IP rate limit;
3. user rate limit;
4. options valid;
5. upload valid (type, size, signature);
6. pages counted;
7. one transaction: idempotency, batch limits, queue length, quota, then charge and job (`queued`);
8. later, the dispatcher takes a slot within the caps and only then sends the document to the OCR
   client.

If any step before 8 refuses, nothing reaches the OCR client, and the uploaded file is removed when
no job was created. The tests prove this with a counting fake client.

| What happened | Pages | Slot |
| --- | --- | --- |
| Refused at steps 1–7 | not charged | not taken |
| Never reached the service (connection refused, or live service not configured) | **refunded** | released |
| Sent, then the service answered with an error | kept | released |
| Sent, then the request timed out | kept | kept until the request limit (§4) |
| Finished | kept | released |
| Background job | kept | released when it ends |
| Deleted while still queued | **refunded** | never taken |
| Deleted or expired later | kept | (as above) |
| Retried after a failure | not charged again (same job) | taken again when it restarts |

**Idempotency.**
- The frontend sends an `Idempotency-Key` header: 8–100 characters from `A–Z a–z 0–9 _ -`.
- It keeps the same key after a timeout, a network error, or **Cancel**. Pressing Process again with
  the same file and settings therefore picks up the job already running (or finished) instead of
  paying twice. A new file or new settings gets a new key.
- On the server, a repeat with the same user and key returns the existing job (processing or done).
  It charges nothing and takes no slot. The same key from another user is an unrelated request.

## 6. Settings (`backend/.env`)

| Variable | Default | Meaning |
| --- | --- | --- |
| `AUTH_SESSION_HOURS` | 12 | Session lifetime |
| `LOGIN_RATE_LIMIT_PER_MINUTE` | 5 | Sign-in attempts per minute, per IP and per username |
| `OCR_USER_RATE_LIMIT_PER_MINUTE` | 10 | Documents per minute per user |
| `OCR_IP_RATE_LIMIT_PER_MINUTE` | 30 | Documents per minute per client IP |
| `OCR_DAILY_PAGE_QUOTA` | 100 | Pages per user per UTC day |
| `MAX_CONCURRENT_JOBS_PER_USER` (or `OCR_MAX_ACTIVE_JOBS_PER_USER`) | 2 | Documents running at once per user |
| `OCR_MAX_ACTIVE_JOBS_GLOBAL` | 4 | Documents running at once for everyone; blank = no cap |
| `MAX_QUEUED_JOBS_PER_USER` | 20 | Documents waiting per user |
| `MAX_JOB_ATTEMPTS` | 3 | Tries per document (first run plus retries) |
| `ASSISTANT_RATE_LIMIT_PER_MINUTE` | 20 | Assistant messages per minute per user |
| `TRUSTED_PROXY_IPS` | (blank) | Reverse proxies whose `X-Forwarded-For` is believed |

Every default above is an **illustrative value**. `SESSION_DAYS` (anonymous cookies) has been
removed.

## 7. Database

Five relational tables in the same PostgreSQL database as the `documents` table (see
[DATABASE.md](DATABASE.md)). OCR results stay nested JSON documents (`JSONB`). Accounting is
relational because it needs uniqueness, sums and atomic checks.

- `users(id, username, password_hash, active BOOLEAN, created_at TIMESTAMPTZ)`, with a unique index
  on `lower(username)` (usernames are not case-sensitive)
- `sessions(token_hash PK, user_id → users ON DELETE CASCADE, created_at, expires_at TIMESTAMPTZ)`
- `rate_events(key, at DOUBLE PRECISION)`
- `page_charges(job_id PK, user_id, day DATE, pages CHECK > 0, idem_key, created_at)`
- `job_slots(job_id PK, user_id, service_job_id, created_at, released_at TIMESTAMPTZ)`

The tables are created with `CREATE TABLE IF NOT EXISTS` at startup. Data from the earlier SQLite
version is copied once with `scripts/migrate_sqlite.py`. The retention sweeper prunes expired sessions, old rate
events, page charges from before yesterday (UTC) and slots released more than two days ago.

## 8. Deployment notes

- Serve the site over **HTTPS** outside development, or browsers drop the `Secure` cookie. Put the
  frontend and `/api` on the same site (one origin behind a proxy is simplest).
- The OCR service (hgpu122) must **not** be reachable directly by users. These limits protect the
  GPUs only if every request goes through this backend. Keep the service on the private network,
  with its API key held only by the backend.
- Run one backend process per database and `DATA_DIR` (a second one refuses to start). The limits
  themselves are atomic in the database, but the queue's dispatcher and the upload gate live in the
  process.

## 9. Open decisions for the supervisor

1. Real numbers for every limit in §6, especially the daily page quota and the user and global caps
   for the GPU node.
2. Account provisioning: who creates accounts; whether to add password rules, expiry or SSO later.
3. The refund policy for failures after dispatch (currently no refund) and for cancellation.
4. Whether the service should get a real cancel endpoint, so that Cancel frees the GPU and slot
   early. Today Cancel only stops the browser waiting.
5. The reverse-proxy addresses for `TRUSTED_PROXY_IPS`, and how the OCR service is fenced off from
   direct access.
6. The quota day: UTC (current) or Malaysia time.
