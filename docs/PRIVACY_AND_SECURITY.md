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
  ├─▶ DATA_DIR/platform.db        the job as one nested JSON object: result, corrections, file name
  │
  ▼
OCR service ─────────────────────── mock mode: none (sample results, nothing leaves the backend)
                                    live mode: the supervisor's OCR service on the private network
  │  result
  ▼
SQLite (nested JSON) ─▶ review in the browser ─▶ exports built in the browser, saved on the user's device

AI assistant, ONLY when the user ticks "Allow assistant to use extracted document text":
  text the browser already shows ─▶ include_document_context=true ─▶ backend ─▶ LLM (Ollama)
```

| Component | Where it runs | Who manages it |
|---|---|---|
| Browser app (React) | The user's device | This project |
| Backend (FastAPI) | The platform server | This project |
| Files and SQLite database (`DATA_DIR`) | The platform server's disk, not encrypted at rest | This project; disk security is the server's |
| OCR service | Mock mode: nowhere. Live: the supervisor's GPU server, reached over a private network | The supervisor (`ocr-service-main`, read-only for this project) |
| AI model | Ollama at `LLM_BASE_URL` (default `http://localhost:11434`, the platform server itself). Disabled unless `LLM_ENABLED=true` | Whoever runs the platform server |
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
  - simulated or real OCR: `ocr_mode`;
  - where the assistant's model runs: `model_location` in `GET /api/assistant/status`, one of
    `mock`, `platform_server` or `other_server`, never the URL.

  The page waits for these values rather than guessing.
- The wording makes no claim of encryption, confidentiality or legal compliance; a unit test fails
  if such words appear.

## 3. Retention and deletion

- **`RETENTION_HOURS`** (default **24**) is counted from upload. The retention sweeper runs at
  startup and every `SWEEPER_INTERVAL_SECONDS` (300). It removes the job (result, corrections, file
  name) and its stored file. It also removes orphaned files and abandoned partial uploads
  (`incoming/*.part`, after 1 h), then checkpoints the WAL so deleted data doesn't linger. Expired
  documents are hidden from every endpoint even before the sweeper runs. Details:
  [DATABASE.md](DATABASE.md).
- **Delete** (My documents, or the review page) removes the row and the file at once, for the
  owner only (`404` for anyone else). Nothing is kept for recovery.
- **Nothing else is stored on the platform:**
  - previews and exports are made in the browser;
  - assistant conversations aren't stored anywhere (they live in the page until reload);
  - the language choice is the only thing kept in `localStorage`.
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
- Below the box, the user is told where the text would go: sample replies (nothing sent), the
  model on this platform's own server, or a model on a separate server set up by the administrator.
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
