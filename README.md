# OCR Platform (prototype)

A web platform for uploading documents, sending them to the existing **Document OCR Service**
(`ocr-service-main`), and reviewing the structured results: text, tables, formulas, pictures,
bounding boxes and page quality flags.

> **Status: Day 1 prototype.** The platform runs in **mock mode**: OCR results are predefined,
> synthetic sample data. They are **not** a recognition of the file you upload. The real OCR service
> is not connected yet; that is done later by setting environment variables (see
> [docs/API_INTEGRATION.md](docs/API_INTEGRATION.md)).

```
Browser (React) ──▶ Platform backend (FastAPI, :8000) ──▶ OCR integration layer ──▶ mock fixtures  (now)
                                                                               └──▶ OCR service   (later)
```

## Technology stack

| Part | Tools |
|---|---|
| Frontend | React 19, TypeScript 7, Vite 8, Tailwind CSS 4, React Router 8, Lucide icons, native `fetch` |
| Backend | Python 3.11+ (developed on 3.13), FastAPI, Uvicorn, Pydantic 2, pydantic-settings, HTTPX, python-multipart |
| Quality | Pytest (backend), oxlint + Prettier + `tsc` (frontend) |

## Prerequisites

- Python 3.11 or newer
- Node.js 20.19+ (developed on Node 26) and npm

## Backend: install and run

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip install -r requirements.txt
cp .env.example .env                          # optional: every setting has a safe default
.venv/bin/uvicorn app.main:app --reload --port 8000
```

- API base: <http://localhost:8000/api>
- Swagger UI: <http://localhost:8000/docs>
- Health check: <http://localhost:8000/api/health>

Run the tests:

```bash
cd backend
.venv/bin/python -m pytest
```

## Frontend: install and run

```bash
cd frontend
npm install
cp .env.example .env.local    # optional: defaults to http://localhost:8000/api
npm run dev                   # http://localhost:5173
```

Other scripts: `npm run build` (type-check and production build), `npm run lint`, `npm run format`,
`npm run format:check`, `npm run typecheck`.

Open the app at **http://localhost:5173** (not `127.0.0.1`, unless you add that origin to
`CORS_ORIGINS` in `backend/.env`).

## Environment configuration

Backend (`backend/.env`, see [`backend/.env.example`](backend/.env.example)):

| Variable | Default | Meaning |
|---|---|---|
| `APP_NAME` / `APP_ENV` | `OCR Platform` / `development` | Display name and environment label |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | Used by `python -m app.main` |
| `OCR_MOCK_MODE` | `true` | `true` = predefined results, no network. `false` = call the real service |
| `OCR_SERVICE_URL` | *(empty)* | Base URL of the OCR service, e.g. `http://ocr-host:8088` |
| `OCR_SERVICE_API_KEY` | *(empty)* | Bearer key for the OCR service. Backend only, never sent to the browser |
| `OCR_REQUEST_TIMEOUT` | `120` | Seconds to wait for the OCR service |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated browser origins allowed to call the API |
| `MAX_UPLOAD_MB` | `100` | Upload size limit (matches the service's default) |
| `OCR_MOCK_DELAY_SECONDS` | `0.8` | Artificial delay in mock mode so the loading state is visible |

Frontend (`frontend/.env.local`): `VITE_API_BASE_URL` (default `http://localhost:8000/api`). Anything
prefixed `VITE_` is bundled into the browser code, so never put secrets there.

## Trying mock OCR processing

1. Start the backend and the frontend.
2. Open <http://localhost:5173>. The header should show **Backend connected** and **Mock mode · simulated OCR**.
3. Drag in (or browse for) a PDF, JPG/JPEG, PNG, BMP, TIF/TIFF or WebP file. Use a synthetic or non-sensitive file.
4. Optionally pick a processing mode, advanced options, and a **Mock scenario**:
   standard text, multi-page, table, formulas, pictures and captions, quality warnings, empty/partial,
   or a processing failure.
5. Click **Process document**. You are taken to **Document review**, which shows the original file on
   the left and the simulated result on the right, clearly labelled as simulated.

From the command line:

```bash
curl -X POST http://localhost:8000/api/ocr/process \
  -F "document=@sample.pdf" -F "mode=auto" -F "mock_scenario=table"
```

## Project layout

```
ocr-platform/
├── backend/
│   ├── app/
│   │   ├── main.py              app factory, CORS, routers
│   │   ├── config.py            settings from environment / .env
│   │   ├── errors.py            PlatformError + one JSON error shape
│   │   ├── dependencies.py      shared settings / OCR client for routes
│   │   ├── routes/              health.py, ocr.py  (thin HTTP handlers)
│   │   ├── services/            file_service.py, ocr_client.py, mock_ocr.py, live_ocr.py
│   │   ├── schemas/             ocr_service.py (service contract), platform.py (our API)
│   │   └── mocks/fixtures/      8 synthetic JSON responses
│   ├── tests/                   pytest suite
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/          common/, layout/, upload/, viewer/
│   │   ├── pages/               UploadPage.tsx, ReviewPage.tsx
│   │   ├── hooks/               health polling, capabilities, object URLs
│   │   ├── context/             in-memory session (current file + result)
│   │   ├── services/api.ts      the only module that calls the backend
│   │   ├── types/ocr.ts         TypeScript mirror of the API contract
│   │   └── utils/format.ts
│   └── .env.example
└── docs/                        ARCHITECTURE.md, API_INTEGRATION.md, DEVELOPMENT_LOG.md
```

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the pieces fit together and why
- [docs/API_INTEGRATION.md](docs/API_INTEGRATION.md): the OCR service contract, the platform API, and how to go live
- [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md): daily progress, decisions and test results
