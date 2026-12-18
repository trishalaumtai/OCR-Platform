# Privacy and security (baseline)

The supervisor's requirement (TECHNICAL_ADVICE.md item 4): *"Uploads and extracted text are personal
data. Need a notice, a retention rule, HTTPS, no document text or file names in logs, and the
assistant's 'send document text' option kept off by default."*

This page describes what the prototype **actually does**, checked in code and tests. It is not a
legal policy and makes no compliance claim (GDPR, PDPA, or any other law or standard).

## 1. Data flow

```
Browser (signed in)
  │  upload: file + goal (+ PDF password, only for a PDF that needs one)   (HTTPS in production: see §6)
  ▼
FastAPI backend ── checks: sign-in, rate limits, file type/size/signature, page quota
  │                 a password-protected PDF is unlocked in memory; the password is then dropped
  ├─▶ DATA_DIR/files/…            original file (or the unlocked copy of a protected PDF), under a
  │                               generated name (never the user's file name)
  ├─▶ PostgreSQL (DATABASE_URL)  the job as one nested JSON object: result, corrections, key
  │                               information, file name
  │
  ▼
OCR service ─────────────────────── the supervisor's OCR service on the private network
                                    (OCR_SERVICE_URL; without it every document fails, nothing is faked)
  │  result
  ▼
PostgreSQL (nested JSON) ─▶ review in the browser
  │
  ├─▶ single export: generated on the backend from the stored result + corrections
  │     (scratch file in DATA_DIR/exports/tmp, deleted once sent) ─▶ saved on the user's device
  └─▶ ZIP of several documents: built in the background on the backend
        ─▶ DATA_DIR/exports/<export id>.zip, kept until it expires or is deleted ─▶ downloaded

Key information (with form fields and checkboxes): platform rules over the stored text, on the
backend; no model, nothing sent anywhere.

Comparing two documents: computed on the backend from the owner's two stored texts on each
request, sent to the browser, never stored; no model.

AI assistant, ONLY when the user ticks "Allow assistant to use extracted document text":
  text the browser already shows ─▶ include_document_context=true ─▶ backend ─▶ LLM (Ollama)

AI document tools, ONLY after the consent dialog for that run (consent: true, checked by the backend):
  backend reads the owner's stored text (with corrections) ─▶ LLM (Ollama) ─▶ result stored in
  ai_tasks until the document expires or is deleted
  (compare tool: the list of differences between TWO of the owner's documents ─▶ LLM; the result
  is kept until EITHER document expires or is deleted)
```

| Component | Where it runs | Who manages it |
|---|---|---|
| Browser app (React) | The user's device | This project |
| Backend (FastAPI) | The platform server | This project |
| Files (`DATA_DIR`: uploads and ZIP exports) and the PostgreSQL database | The platform server's disk, not encrypted at rest. In deployment PostgreSQL 17 runs in its own Docker container on a private Docker network, published only on `127.0.0.1`; the app connects as a non-superuser role that owns only its own databases. The database password is in `backend/.env` only | This project; disk security is the server's |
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
  startup and every `SWEEPER_INTERVAL_SECONDS` (300). It removes the job (result, corrections, key
  information, file name), its stored file and its AI tool results. It also removes orphaned files and abandoned partial uploads
  (`incoming/*.part`, after 1 h), then vacuums the tables so the space is reused (the deleted bytes are not wiped from disk until overwritten: disk encryption covers that). Expired
  documents are hidden from every endpoint even before the sweeper runs. Details:
  [DATABASE.md](DATABASE.md).
- **Delete** (My documents, or the review page) removes the row and the file at once, for the
  owner only (`404` for anyone else), together with every ZIP export that contains the document and
  its AI tool results. Nothing is kept for recovery.
- **Password-protected PDFs.** The OCR service has no password option, so the backend opens the PDF
  with the password the user typed and stores and sends the **unlocked copy** instead of the
  original. That copy is kept privately with the document (owner-checked, under a generated name)
  and deleted with it, like any upload. **Exports of it, e.g. the searchable PDF, are no longer
  password-protected**: whoever has the downloaded file can open it. The password is used once in
  memory and is never stored, logged, put in an error message, or sent to the OCR service or the AI
  model; `tests/test_pdf_password.py` captures every log record to check. In the browser it is kept
  only in the upload page's memory and forgotten when the file changes and after the upload. PDFs
  protected only against editing are left as they are and never ask for a password.
- **Key information** (`field_request`, `fields`, `field_corrections`) is stored in the job beside the
  result and deleted with it. It is found by platform rules; nothing leaves the server for it. Since
  Priority 2 this includes form fields, checkboxes and the user's checkbox ticks
  (`field_corrections.checkboxes`), and the job's `picture_options` (the user's two upload choices,
  no document content).
- **AI document-tool results** (summaries, translations, answers, suggestions, and the question or
  request typed by the user) are stored in the `ai_tasks` table, owner-checked, until the document
  expires or is deleted (or the user deletes the result). They never hold a copy of the document.
- **Comparison explanations** (`compare` AI tool) describe **two** documents, so they follow both:
  the task stores the other document's id (`params.other`), its expiry is the **earlier** of the two
  documents' expiry times, and deleting **either** document (Delete, batch delete, or the sweeper
  finding it expired or gone) deletes the task. A task whose other document disappears before it
  runs is dropped. So an explanation never keeps text from a deleted document
  (`tests/test_compare.py` covers both deletions, batch deletion and expiry).
- **Comparisons** themselves (`POST /api/ocr/compare`) are never stored: they are computed on each
  request, owner-checked for both documents, and returned to the browser only.
- **Exports are generated on the server.** Every download (Word, PDF, Excel, TXT, Markdown, CSV,
  JSON, HTML, LaTeX, the AI knowledge base and the pictures ZIP) is made by the backend from the stored result with the saved corrections:
  - a single download is written to a scratch file under `DATA_DIR/exports/tmp/` and deleted once it
    has been sent (or when generating fails); the sweeper removes any scratch file left by a crash
    after 1 h;
  - a **ZIP of several documents** is stored on the server (`DATA_DIR/exports/<export id>.zip`, plus a
    row in the `exports` table holding the owner, format, document ids and counts, no file names or
    text) **until it expires or is deleted**. Its expiry is the **earliest expiry of the documents it
    contains**, so it never outlives them; deleting any of those documents (or their batch) deletes
    the export, and the user can delete it directly (`DELETE /api/ocr/exports/{id}`). The sweeper
    deletes expired exports and their files, and removes ZIP files no export owns;
  - exports are owner-checked like documents (`404` for anyone else); file names on disk are
    export ids or random names, never the user's file name.
- **Nothing else is stored on the platform:**
  - previews are made in the browser; downloaded export files are saved on the user's device, where
    the platform cannot delete them;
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
- key-information values;
- chat messages, replies or the assistant's document context; AI tool questions, requests, prompts
  or model replies;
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
- **Exports:** the exporter package (`services/exports/`) logs nothing. The export worker
  (`services/export_worker.py`) and `services/export_support.py` log only export ids, job ids,
  counts and exception class names (`type(error).__name__`), never file names, exception messages or
  document content; the one `log.exception` (a failed claim of the next export) is a database
  error, not document data. `tests/test_privacy.py` runs single exports and a ZIP export with
  sentinel file names and text and checks that none of them reach the logs.
- **Key information and AI tools:** `tests/test_privacy.py` also runs every AI tool over a document
  whose text, question and request are sentinels (with the fake model), and extracts key information
  from sentinel values, and checks that none of them reach the logs. The AI worker logs task and job
  ids, the tool, counts, durations and codes; the rules log only an exception class if they fail.
- **PDF passwords:** `tests/test_pdf_password.py` checks that the password appears in no log record
  and is not stored; an overlong password is refused without being echoed.
- **Access log (uvicorn):** method, path, status and client IP. Paths contain only random job and
  export ids and the OCR service's picture names (`picture_0.png`); no API route takes personal data
  in the query string (the export route's query is only `format`, `table` and `language`). The
  download file name travels in the `Content-Disposition` response header, which is not logged.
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

### AI document tools

- **Consent before every run.** The review page's AI tools (summary, translation, question, find,
  OCR review, missing key information) open a dialog each time, before anything is sent. It says
  what is sent (this document's recognised text: all pages, some pages, or only the pages most
  relevant to the request; never the original file), where it goes (this platform's server or
  another server set up by the administrator, from `model_location`), that nothing is sent to
  outside AI providers, that nothing in the document changes unless a suggestion is accepted, and
  that results can be wrong. Its checkbox is never ticked in advance.
- **"Don't ask me again in this browser" (18 Dec 2026, at the product owner's request).** The dialog
  has a second box, also never ticked in advance and usable only once the consent box is ticked.
  If it is ticked when the run is sent, the browser stores `ocr-platform.ai-consent = always` in
  localStorage (nothing else: no document, text or user data), and later AI tool runs in that
  browser start without the dialog, sending the same `consent: true` the server still requires.
  The Privacy page shows the choice and turns asking back on ("Ask me every time again"). It is per
  browser: another browser or a cleared browser asks again. The chat assistant's own
  "use extracted document text" box is unchanged (per result, off by default).
- **Comparison explanation: consent covers two documents.** "Explain the differences with AI" on the
  compare page uses the same dialog; it says that the recognised text of **both** documents and the
  list of differences between them are sent. The backend checks that the other document
  (`params.other`) is the signed-in user's own and finished (`404` / `409` otherwise). The model
  actually receives the computed list of differences with page numbers, cut to `AI_CHUNK_CHARS`,
  quoting changed lines from both documents, not the two full texts.
- **The backend enforces it.** `POST /api/ocr/jobs/{id}/ai` refuses anything but `consent: true`
  with `422 consent_required` before any other check. Ownership is checked on the server: the
  backend reads the text of the signed-in user's own document; the browser cannot send text or
  choose the model or prompt (unknown request fields are rejected).
- **Only the needed text.** Question and find send only the most relevant pages (listed in
  `pages_used`); other tools send the whole recognised text in chunks. Nothing is silently cut:
  documents over `AI_MAX_DOCUMENT_CHARS` are refused for summary, translation and review.
- **Untrusted text.** The document is sent inside the untrusted-document delimiters with a
  system prompt that says it is data, not instructions. Tested with a fake model and a document that
  contains instructions; a real small model can still be misled (README, Known limitations).
- **Nothing changes by itself.** Results are stored separately from the document. Review and
  key-information suggestions are applied only when the user accepts one, through the normal,
  undoable corrections.
- The same model server as the chat assistant; no fallback to another provider.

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
  other origins get `403 origin_not_allowed` (CSRF). Only `Content-Disposition` (export file names)
  and `Retry-After` are exposed to those origins.

## 7. Other baseline protections (verified, unchanged)

- **Ownership:** every job, file, picture, corrections, key-information, AI tool, export, compare
  and delete route is scoped to the signed-in user. Other users get `404` (for a comparison, without
  saying which of the two documents).
- **Export files:** the HTML export has no scripts or external resources (a Content-Security-Policy
  meta tag allows only inline styles and `data:` images) and escapes all document text; Excel files
  contain no formula cells and CSV cells that a spreadsheet would run as a formula get a leading
  apostrophe; the JSON export leaves out the owner, user id, storage paths, the service job id and
  media URLs. ZIP entry names are made safe (no path traversal) and de-duplicated.
- **Untrusted LaTeX from the OCR (Priority 2).** Formula and table LaTeX is document content: a
  scanned page could contain `\input{/etc/passwd}` or `\write18{...}`, which would run when someone
  compiles the `.tex` export. The LaTeX export passes OCR LaTeX through only when every command is on
  a token-level allow-list of maths and table commands, environments are limited to a few maths and
  table ones, braces balance and there is no `%`, `#`, `^^` or non-ASCII character; anything else is
  written as escaped text. `\input`, `\include`, `\write`, `\read`, `\openout`, `\immediate`, `\def`,
  `\catcode`, `\csname`, `\usepackage` and `\documentclass` therefore never come from a document
  (injection tests in `tests/test_exports_latex.py`). The file loads `graphicx` but never includes a
  file. Whether the file compiles with pdflatex has not been verified (no TeX installed).
- **MathML sanitising (Priority 2).** The HTML export turns formulas into MathML with
  `latex2mathml`, which copies some input through unescaped (`\text{<b>}`, `\href` as an `href`
  attribute). Its output is therefore parsed and rebuilt from an allow-list of MathML element and
  attribute names, with every value escaped again: no `href`, event handlers, `<script>` or
  `<style>`. Anything outside the list, any leftover command, malformed output or output over 50 kB
  falls back to the plain readable-text rendering (`tests/test_exports_mathml.py`). The page's CSP
  (no scripts) still applies.
- **The knowledge-base export** (`.jsonl`) contains document text and the job id, but no owner or
  user ids.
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
| 4 | **Encryption at rest** for PostgreSQL's data directory and `DATA_DIR` (uploaded files and ZIP exports) | Deleted rows and files stay on disk until overwritten (DATABASE.md, "Deleted data on disk") | Disk encryption on the server | Deployment |
| 5 | **Backups that respect the 24 h deletion** | A normal nightly backup keeps "deleted" documents for weeks | Either no backup of `documents`, `batches`, `exports`, `ai_tasks`, `DATA_DIR/files` and `DATA_DIR/exports`, or backups kept under 24 h; accounts can be backed up normally | Supervisor decision |
| 6 | **HTTPS for the website** (§6) | Sessions and documents would otherwise travel in plain text; the session cookie needs it | Reverse proxy and certificate; `TRUSTED_PROXY_IPS` | Deployment |
| 7 | **OCR service reachable only from the backend** | Users must not bypass the platform's limits or reach the GPU directly | Private network or firewall; the service's API key only in `backend/.env` | Deployment |
| 8 | **File permissions** on `backend/.env` (`600`) and `DATA_DIR` (backend user only) | The `.env` holds the database password and the OCR service key | The server | Deployment |
| 9 | **Real limit values** (daily pages, per-user and global GPU caps) | The defaults are illustrative (ACCESS_CONTROL.md §9) | `backend/.env` | Supervisor decision |
| 10 | **A legal privacy notice and a PDPA determination** for client personal data | The in-app notice (§2) is not a legal policy | Organisation | Supervisor / organisation |

Until items 1, 2 (if applicable), 4, 6 and 7 are done, use the platform with test or sample documents only.
