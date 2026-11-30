# Development log

## Day 1: Monday 30 November 2026 (Week 1: platform foundation)

### Objectives

Set up a clean full-stack foundation: review the OCR service contract, create the frontend and backend,
build a mock-first OCR integration layer with validated fixtures, and connect upload → backend → review.

### Completed

1. **Reviewed `ocr-service-main`** (read-only): README, CONTRACT.md v2.3, `main.py`, `schemas.py`,
   `config.py`, `documents.py`, `pipeline.py`, `jobs.py`, API tests and env example. Findings are in
   [API_INTEGRATION.md](API_INTEGRATION.md) §1, including corrections to earlier assumptions
   (options are query params, page numbers are zero-based, confidence only from nemoretriever-ocr,
   contract v2/v2.3 fields).
2. **Project setup**: `ocr-platform/` with its own Git repository (nothing committed yet), root `.gitignore`
   that excludes `.env`, virtualenvs, `node_modules` and build output.
3. **Backend** (FastAPI): settings via pydantic-settings, CORS restricted to the frontend origin,
   unified error format, `GET /api/health`, `GET /api/ocr/options`, `POST /api/ocr/process`,
   Swagger at `/docs`.
4. **Integration layer**: `OcrClient` interface, `MockOcrClient` (default) and `LiveOcrClient`
   (HTTPX, Bearer auth, timeout and status mapping, response validation, no fallback to mock).
5. **Mock fixtures**: 8 synthetic JSON files (standard, multi-page, table, formula, pictures,
   quality warnings, empty/partial, failure), Pydantic models mirroring the contract, TypeScript types.
6. **Upload validation**: extension allow-list, chunked size limit, empty-file check, magic-byte check,
   filename sanitising, in-memory only.
7. **Frontend** (React + TS + Vite + Tailwind): app shell with sidebar, header, backend connection
   indicator and mock-mode badge; upload page (drag and drop, browse, file card, local preview,
   mode/engine/picture options, mock scenario picker, loading and error states); basic review page
   (original document beside the raw results, simulated banner, warnings, per-page quality badges,
   element type/source/confidence/bbox, LaTeX shown as source).
8. **Documentation**: README, ARCHITECTURE, API_INTEGRATION, this log.

### Files created

- Root: `.gitignore`, `README.md`, `docs/ARCHITECTURE.md`, `docs/API_INTEGRATION.md`, `docs/DEVELOPMENT_LOG.md`
- Backend: `requirements.txt`, `.env.example`, `pytest.ini`;
  `app/{__init__,main,config,errors,dependencies}.py`; `app/routes/{health,ocr}.py`;
  `app/services/{file_service,ocr_client,mock_ocr,live_ocr}.py`; `app/schemas/{ocr_service,platform}.py`;
  `app/mocks/fixtures/*.json` (8); `tests/{conftest,test_health,test_mock_fixtures,test_ocr_process,test_live_client}.py`
- Frontend (scaffolded with `create-vite` react-ts, then demo files removed): `.env.example`,
  `.prettierrc.json`, `.prettierignore`, `vite.config.ts`, `index.html`, `public/favicon.svg`;
  `src/{main,App}.tsx`, `src/index.css`, `src/vite-env.d.ts`; `src/types/ocr.ts`; `src/services/api.ts`;
  `src/context/{ocrSessionContext.ts,OcrSessionProvider.tsx}`;
  `src/hooks/{useBackendHealth,useOcrCapabilities,useObjectUrl}.ts`; `src/utils/format.ts`;
  `src/components/layout/{AppShell,Sidebar,TopBar}.tsx`;
  `src/components/common/{Alert,PageHeader,Panel,StatusDot}.tsx`;
  `src/components/upload/{FileDropzone,SelectedFileCard,ProcessingOptionsForm}.tsx`;
  `src/components/viewer/{DocumentPreview,ElementItem,PageResult,QualityBadge,ResultSummary}.tsx`;
  `src/pages/{UploadPage,ReviewPage}.tsx`

### Problems encountered and decisions

| Problem | Resolution |
|---|---|
| Only Python 3.13 is installed (the brief suggests 3.11) | Used 3.13 in a project virtualenv; all dependencies support it. Docs say "3.11 or newer" |
| The current Vite template ships TypeScript 7 and oxlint; `typescript-eslint` requires TypeScript `<6.1` (npm `ERESOLVE`) | Kept oxlint instead of forcing incompatible packages or downgrading TypeScript. Prettier added as planned |
| React Router is now v8, lucide-react v1 | Verified the exports used (`createBrowserRouter`, `NavLink`, icon names) before writing code |
| oxlint flagged `setState` inside an effect in `useObjectUrl` | Reworked to derive the value during render; one documented suppression remains for the legitimate create/revoke of the blob URL (a `useMemo` version would break under StrictMode) |
| A filename test with a control character failed: the test client percent-encodes it before it reaches the server | Fixed the test, not the code: the endpoint test now covers path stripping; control characters are tested on `sanitize_filename` directly |
| Service warnings number pages from 0, the UI from 1 | Added a note under the warnings list |
| Starlette prints a deprecation warning recommending `httpx2` for its TestClient | Harmless for now; noted for a later dependency review |

Other decisions are listed in [ARCHITECTURE.md](ARCHITECTURE.md) §6.

### Test results (all run on 30 Nov 2026)

| Check | Result |
|---|---|
| Backend `pytest`: health, CORS, secret hiding, fixture contract round-trips, all 8 formats, validation errors, size limit, sanitising, scenarios, live client against a fake transport (request shape, auth header, 9 error mappings, connection error, timeout), live mode without URL; real network blocked in all tests | **71 passed** |
| Backend started with uvicorn; `curl` health, `/docs` (200), process with `mock_scenario=table`, `.docx` rejected, CORS preflight from `localhost:5173` | Pass |
| Frontend `tsc -b` type-check, `oxlint`, `prettier --check`, `vite build` | Pass (no warnings) |
| Built bundle scanned for `OCR_SERVICE_API_KEY`, `OCR_SERVICE_URL`, `Bearer`, service host names | None found |
| Headless Chrome walkthrough (puppeteer-core, run from a scratch folder, not a project dependency): redirect to `/upload`; header shows backend connected + mock mode; History/Settings marked Soon; `.docx` rejected; PNG preview; loading state; review shows simulated notice, file name, fixture content, warnings; quality scenario shows Review badge, confidence and trim info; failure scenario shows simulated 502 and stays on upload; empty review state; backend blocked → "Backend unavailable" with readable message; only `localhost:5173`, `localhost:8000` and local `blob:` URLs requested | **19/19 checks passed** |

Not tested: the live client against the real OCR service (not available, by design); PDF preview in the
browser (the automated test used a PNG); Safari/Firefox.

### Remaining for Day 2

- Commit the Day 1 baseline to Git once reviewed.
- Add a frontend test runner (Vitest + Testing Library) for `api.ts`, validation and key components.
- PDF.js page rendering in the preview (replacing the browser's built-in viewer) as the base for the Week 2 viewer.
- Page navigation and zoom on the review page.
- Decide how the review page should behave on reload (today the result lives in memory only).
- Plan the async-job flow (`202` → poll `/ocr/jobs/{id}`) so documents over 10 pages work in live mode.
