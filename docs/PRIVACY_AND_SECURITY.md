# Privacy and security (baseline)

The supervisor's requirement (TECHNICAL_ADVICE.md item 4): *"Uploads and extracted text are personal
data. Need a notice, a retention rule, HTTPS, no document text or file names in logs, and the
assistant's 'send document text' option kept off by default."*

This page describes what the prototype **actually does**, checked in code and tests. It is not a
legal policy and makes no compliance claim (GDPR, PDPA, or any other law or standard).

## 1. Data flow

```
Browser (signed in)
  │  upload: file + goal                                   (HTTPS in production: see §6)
  ▼
FastAPI backend ── checks: sign-in, rate limits, file type/size/signature, page quota
  │
  ├─▶ DATA_DIR/files/…            original file, under a generated name (never the user's file name)
  ├─▶ PostgreSQL (DATABASE_URL)  the job as one nested JSON object: result, corrections, file name
  │
  ▼
OCR service ─────────────────────── the supervisor's OCR service on the private network
                                    (OCR_SERVICE_URL; without it every document fails, nothing is faked)
  │  result
  ▼
PostgreSQL (nested JSON) ─▶ review in the browser ─▶ exports built in the browser, saved on the user's device

AI assistant, ONLY when the user ticks "Allow assistant to use extracted document text":
  text the browser already shows ─▶ include_document_context=true ─▶ backend ─▶ LLM (Ollama)
```

| Component | Where it runs | Who manages it |
|---|---|---|
| Browser app (React) | The user's device | This project |
| Backend (FastAPI) | The platform server | This project |
| Files (`DATA_DIR`) and the PostgreSQL database | The platform server's disk, not encrypted at rest. In deployment PostgreSQL 17 runs in its own Docker container on a private Docker network, published only on `127.0.0.1`; the app connects as a non-superuser role that owns only its own databases. The database password is in `backend/.env` only | This project; disk security is the server's |
| OCR service | The supervisor's GPU server, reached over a private network | The supervisor (`ocr-service-main`, read-only for this project) |
| AI model | Ollama at `LLM_BASE_URL` (default `http://localhost:11434`, the platform server itself). In deployment Ollama (`gemma4:e4b`) runs in its own Docker container on the same private Docker network, published only on `127.0.0.1`. Disabled unless `LLM_ENABLED=true` | Whoever runs the platform server |
| HTTPS / TLS | A reverse proxy in front of the platform | The supervisor's deployment (not verified) |

No document data goes to a public cloud service in the current configuration. The backend never
falls back to another OCR or AI provider when one is unavailable (tested).

## 2. Privacy notice (frontend)

- **On the upload page**, next to the upload area: a short notice that documents may contain
  personal information, the retention period, manual deletion, and that the assistant only sees
  document text when switched on. It links to the privacy page.
- **Privacy page** (`/privacy`, in the sidebar): what is processed and why, where documents are
  read, how long they are kept, copies the platform cannot delete, the assistant, server records,
  and the HTTPS requirement.
- English and Bahasa Melayu. Wording that depends on the set-up comes from the backend:
  - the retention period: `retention_hours` in `GET /api/ocr/options`;
  - where the assistant's model runs: `model_location` in `GET /api/assistant/status`, one of
    `platform_server` or `other_server`, never the URL.

  The page waits for these values rather than guessing.
- The wording makes no claim of encryption, confidentiality or legal compliance; a unit test fails
  if such words appear.

## 3. Retention and deletion

- **`RETENTION_HOURS`** (default **24**) is counted from upload. The retention sweeper runs at
  startup and every `SWEEPER_INTERVAL_SECONDS` (300). It removes the job (result, corrections, file
  name) and its stored file. It also removes orphaned files and abandoned partial uploads
  (`incoming/*.part`, after 1 h), then vacuums the tables so the space is reused (the deleted bytes are not wiped from disk until overwritten: disk encryption covers that). Expired
  documents are hidden from every endpoint even before the sweeper runs. Details:
  [DATABASE.md](DATABASE.md).
- **Delete** (My documents, or the review page) removes the row and the file at once, for the
  owner only (`404` for anyone else). Nothing is kept for recovery.
- **Nothing else is stored on the platform:**
  - previews and exports are made in the browser;
  - assistant conversations aren't stored anywhere (they live in the page until reload);
  - only two interface preferences are kept in `localStorage`: the language (`ocr-platform.language`)
    and whether the sidebar is open (`ocr-platform.sidebar`); no document or personal data.
- **Kept briefly, without document content** (access control, see ACCESS_CONTROL.md):
  - page charges (job id, user, day, pages; pruned after about 2 days);
  - rate-limit events (the key is a client IP address or a username; removed within minutes by the
    sweeper);
  - sessions (token hash only; until they expire).
- **Not deletable by the platform:** picture crops and job results that the OCR service keeps under
  its own rules (its media folder and job retention). The privacy page says so.

## 4. Logging

The policy is an allowlist. Logs may contain event names, random job ids, status codes, error
categories, file *formats* and sizes, durations and counts. They never contain:
- file names, file contents or OCR text (results, tables, corrections);
- chat messages, replies or the assistant's document context;
- passwords, session tokens, cookies, API keys or `Authorization` headers;
- request bodies;
- file system paths (removed from the startup message in this change).

- Application log calls put details only in structured `extra` fields. These were reviewed one by
  one.
- `tests/test_privacy.py` runs the complete flow with sentinel values and captures every log
  record at every level, including structured fields and tracebacks. That flow is: sign-in (also a
  failed one), upload, result, file, list, corrections, assistant with document text, a damaged
  file, an OCR failure, a refused file type and delete. The test asserts that no sentinel, and not
  the session token, appears. Temporarily adding the chat message to a log call makes it fail, so
  the test does catch leaks.
- **Access log (uvicorn):** method, path, status and client IP. Paths contain only random job ids
  and the OCR service's picture names (`picture_0.png`); no API route takes personal data in the
  query string.
- **Errors to the browser:** a fixed code and message. Unexpected errors return a generic `500`, and
  the traceback goes only to the server log. **Residual:** a traceback can include an exception's
  own message. That was reviewed, not proven impossible.

## 5. AI assistant

- The consent box ("Allow assistant to use extracted document text") starts **off**:
  - for every result, and again after opening another document or reloading the page;
  - it's in-memory React state, never saved.
- Below the box, the user is told where the text would go: the model on this platform's own
  server, or a model on a separate server set up by the administrator.
- **The backend enforces the opt-in.** `include_document_context` defaults to `false`; without it,
  any `document_context` the browser sends is dropped before the prompt is built. Tests inspect the
  real outgoing request to a fake Ollama: with the flag absent or false, the OCR sentinel appears
  nowhere in it; with the flag true, only the chosen text is added.
- **Ownership:** the browser sends text it already received through owner-checked endpoints. The
  assistant endpoint never looks up a document by id, so there is nothing for another user to
  reference. The original file is never sent.
- No chat history is stored on the server, and no automatic fallback to another model exists.

## 6. HTTPS readiness

| | Status |
|---|---|
| Application ready to run behind a TLS-terminating reverse proxy | **Implemented** |
| Actual production TLS termination | **Not verified: supervisor deployment responsibility** |

- **Development:** HTTP on `localhost` is fine.
- **Production:** HTTPS is required before real personal documents are processed.
- **Cookies:**
  - `ocr_session` is `HttpOnly`, `SameSite=Lax` and `Path=/api`;
  - it is `Secure` whenever `APP_ENV` is not `development`, so over plain HTTP nobody can stay
    signed in.
- **Proxy:**
  - run uvicorn with `--no-proxy-headers`;
  - list the proxy in `TRUSTED_PROXY_IPS`;
  - `X-Forwarded-For` is believed only from those addresses.
- **Mixed content:** a production build (`npm run build`) **fails** if `VITE_API_BASE_URL` is a
  public `http://` address. `https://`, a relative `/api` and `localhost` are accepted.
- **CORS:** an explicit `CORS_ORIGINS` list with credentials; never `*`. POST, PUT and DELETE from
  other origins get `403 origin_not_allowed` (CSRF).

## 7. Other baseline protections (verified, unchanged)

- **Ownership:** every job, file, picture, corrections and delete route is scoped to the signed-in
  user. Other users get `404`.
- **Uploads:**
  - checked by extension, MIME type, size limit, magic bytes and structure;
  - stored under generated names inside `DATA_DIR/files`, never under the browser's file name;
  - never served as static files, only through the owner-checked `/file` route;
  - path traversal is tested on the job, file and picture routes.
- **Caching:** every `/api` answer is `Cache-Control: no-store`. Answers that carry document data
  are `private, no-store`: the original file and picture crops (which used to be cacheable for
  1 h). Static frontend assets aren't affected.
- **Secrets:** `.env` and `.env.*` are git-ignored, with only `.env.example` committed. The OCR and
  LLM URLs and keys stay in the backend and are never sent to the browser (tested).
- **Debug:** no debug mode; generic `500`s; `/docs` lists the API without exposing data.

## 8. Advanced / deployment security: supervisor responsibility

Not done here and not claimed:
- **Network and infrastructure:** TLS certificates and the reverse proxy; DNS; firewall and network
  layout, including keeping the OCR service unreachable from users; WAF and API gateway.
- **Storage:** encryption at rest and key management.
- **Assurance:** penetration testing; malware scanning; formal threat modelling; monitoring,
  SIEM and audit logs.
- **Identity:** SSO.
- **Legal:** a legal privacy policy, a PDPA/GDPR determination, data-processing agreements and
  certification.

## 9. Before real client data: checklist

The platform will be connected to the GPU OCR service and hold clients' documents. The application
side (per-user access, hashed passwords and sessions, 24 h deletion, limits that protect the GPU) is
in place. These items are **not**, and each one must be done on the production server before the
first real client document is uploaded:

| # | Item | Why | Where it is set | Owner |
|---|---|---|---|---|
| 1 | **Password login for PostgreSQL.** Homebrew's development setup lets any local program connect without a password ("trust" in `pg_hba.conf`). Production must use `scram-sha-256` | Anyone with an account on the server could otherwise read every client document | `pg_hba.conf` on the database server; a strong password in `DATABASE_URL` (in `backend/.env` only) | Deployment |
| 2 | **TLS to the database** if it runs on another machine | Documents and results would otherwise cross the network unencrypted | `?sslmode=require` (or `verify-full`) in `DATABASE_URL`, a certificate on the database server | Deployment |
| 3 | **A limited database user for the app.** One role owns and creates the tables; the backend connects as a role that can only read and write rows | Limits what a compromised backend can do (no dropping tables, no other databases) | **Partly done:** in deployment the backend connects as a non-superuser role that owns only its own databases (no other databases, no server administration). Splitting table owner and read/write role is not built yet | This project (next step) |
| 4 | **Encryption at rest** for PostgreSQL's data directory and `DATA_DIR` (uploaded files) | Deleted rows and files stay on disk until overwritten (DATABASE.md, "Deleted data on disk") | Disk encryption on the server | Deployment |
| 5 | **Backups that respect the 24 h deletion** | A normal nightly backup keeps "deleted" documents for weeks | Either no backup of `documents`, `batches` and `DATA_DIR/files`, or backups kept under 24 h; accounts can be backed up normally | Supervisor decision |
| 6 | **HTTPS for the website** (§6) | Sessions and documents would otherwise travel in plain text; the session cookie needs it | Reverse proxy and certificate; `TRUSTED_PROXY_IPS` | Deployment |
| 7 | **OCR service reachable only from the backend** | Users must not bypass the platform's limits or reach the GPU directly | Private network or firewall; the service's API key only in `backend/.env` | Deployment |
| 8 | **File permissions** on `backend/.env` (`600`) and `DATA_DIR` (backend user only) | The `.env` holds the database password and the OCR service key | The server | Deployment |
| 9 | **Real limit values** (daily pages, per-user and global GPU caps) | The defaults are illustrative (ACCESS_CONTROL.md §9) | `backend/.env` | Supervisor decision |
| 10 | **A legal privacy notice and a PDPA determination** for client personal data | The in-app notice (§2) is not a legal policy | Organisation | Supervisor / organisation |

Until items 1, 2 (if applicable), 4, 6 and 7 are done, use the platform with test or sample documents only.
