/**
 * Types for the platform API.
 *
 * Section 1 mirrors the existing OCR service's result contract
 * (ocr-service-main/app/schemas.py, contract v2.3) and must stay in sync with
 * backend/app/schemas/ocr_service.py. Section 2 is this platform's own API
 * (backend/app/schemas/platform.py).
 */

// ── 1. OCR service result contract ──────────────────────────────────────────

export const ELEMENT_TYPES = [
  'Title',
  'Section-header',
  'Text',
  'Caption',
  'Table',
  'Picture',
  'Formula',
] as const
export type ElementType = (typeof ELEMENT_TYPES)[number]

export type OcrSource = 'nemotron-parse' | 'nemoretriever-ocr' | 'text_layer'
export type PageQuality = 'ok' | 'review' | 'empty'
export type OcrMode = 'auto' | 'force_ocr' | 'text_layer'
export type OcrEngine = 'auto' | 'nemotron-parse' | 'nemoretriever-ocr'

/** Normalised 0..1 coordinates against the page image, top-left origin. */
export interface BBox {
  xmin: number
  ymin: number
  xmax: number
  ymax: number
}

/** Set when the serving layer cut or cleaned a page's output (contract v2). */
export interface PageTrim {
  rule: string
  mode: 'cut' | 'collapsed'
  runs: number
  element_index: number | null
}

export interface OcrElement {
  type: ElementType
  /** Plain text; LaTeX `tabular` for Table; LaTeX for Formula. */
  text: string
  bbox: BBox
  /** VLM caption for Picture; '' otherwise. */
  description: string
  /** Only provided by the nemoretriever-ocr engine; null otherwise. */
  confidence: number | null
  image_url: string | null
  ocr_source: OcrSource
  /** Original engine class when remapped onto the seven types, e.g. 'List-item'. */
  raw_type: string | null
  truncated: boolean
}

export interface OcrPage {
  /** Zero-based. */
  page_number: number
  text_layer_available: boolean
  trimmed: PageTrim | null
  quality: PageQuality
  /** In reading order as produced by the engine. */
  elements: OcrElement[]
}

export interface OcrResult {
  document_name: string
  page_count: number
  mode_used: OcrMode
  job_id: string
  pages: OcrPage[]
  parser: string | null
  parser_version: string | null
  warnings: string[]
}

// ── 2. Platform API ─────────────────────────────────────────────────────────

export type IntegrationMode = 'mock' | 'live'

export type MockScenario =
  | 'standard'
  | 'multi_page'
  | 'table'
  | 'formula'
  | 'pictures'
  | 'quality_warnings'
  | 'empty'
  | 'failure'
  | 'long_document'

/** What the client wants from the document. The backend turns it into OCR settings. */
export type ExtractionGoal = 'editable_copy' | 'text_only' | 'tables' | 'accessible'
export type ResultView = 'document' | 'text' | 'tables'
/**
 * A goal's preferred formats, best first. txt, md, csv and json are exported in the browser
 * (utils/exportResult.ts); docx and xlsx are planned. The review page marks the first supported
 * one as "Recommended".
 */
export type ExportFormat = 'docx' | 'txt' | 'xlsx' | 'csv' | 'md' | 'json'

export interface GoalInfo {
  id: ExtractionGoal
  label: string
  description: string
  result_view: ResultView
  export_formats: ExportFormat[]
  /** The picture options this goal sends (shown as "Goal default" in Advanced settings). */
  describe_pictures: boolean
  include_crops: boolean
}

/** Options actually sent to the OCR service. null = not sent (the service decides). */
export interface ServiceOptions {
  mode: OcrMode | null
  engine: OcrEngine | null
  describe_pictures: boolean
  include_crops: boolean
}

/** Advanced options; only accepted when the backend enables them (development, or EXPERT_MODE=true). */
export interface ExpertOverrides {
  mode?: OcrMode
  engine?: OcrEngine
  describe_pictures?: boolean
  include_crops?: boolean
}

export interface UploadedFileInfo {
  filename: string
  content_type: string | null
  size_bytes: number
  detected_format: string
}

/** Response of POST /api/ocr/process (HTTP 200). Same shape in mock and live mode. */
export interface ProcessDocumentResponse {
  /** Always 'completed' for a finished result; tells it apart from a future job handle. */
  status: 'completed'
  source: IntegrationMode
  /** True when the result is predefined sample data, not a recognition of the upload. */
  simulated: boolean
  notice: string | null
  mock_scenario: MockScenario | null
  goal: ExtractionGoal
  options: ServiceOptions
  expert_overrides_used: boolean
  uploaded_file: UploadedFileInfo
  result: OcrResult
  /** The platform's id for this stored document (GET /api/ocr/jobs/{job_id}). */
  job_id: string
  /** The reviewer's saved corrections, "page:element" -> text. Empty until some are saved. */
  corrections: Record<string, string>
  /** When the platform deletes the document and its result automatically (ISO 8601, UTC). */
  expires_at: string | null
}

/** One entry of GET /api/ocr/jobs ("My documents"). Mirrors StoredDocument in the backend. */
export interface StoredDocument {
  job_id: string
  filename: string
  detected_format: string
  size_bytes: number
  goal: ExtractionGoal
  status: 'processing' | 'done' | 'failed'
  simulated: boolean
  created_at: string
  expires_at: string
}

export interface HealthResponse {
  status: 'ok'
  service: string
  version: string
  environment: string
  ocr_mode: IntegrationMode
  live_service_configured: boolean
  live_service_auth_configured: boolean
  ocr_service?: 'not_checked' | 'ready' | 'degraded' | 'unreachable'
}

export interface MockScenarioInfo {
  id: MockScenario
  label: string
  description: string
}

/** Response of GET /api/ocr/options. */
export interface OcrCapabilities {
  ocr_mode: IntegrationMode
  supported_extensions: string[]
  max_upload_mb: number
  goals: GoalInfo[]
  default_goal: ExtractionGoal
  /** When false, modes and engines are empty and Advanced settings are hidden. */
  expert_mode: boolean
  modes: OcrMode[]
  engines: OcrEngine[]
  /** Only listed in mock mode with APP_ENV=development. */
  mock_scenarios: MockScenarioInfo[]
  /** How long the backend waits for the OCR service (OCR_REQUEST_TIMEOUT). */
  processing_timeout_seconds: number
  /** RETENTION_HOURS: stored documents are deleted this long after upload. */
  retention_hours: number
}

/**
 * HTTP 202 from POST /api/ocr/process (and GET /api/ocr/jobs/{job_id}) while a long document is
 * processed in the background (PDFs over 10 pages; the "long_document" mock scenario).
 * services/api.ts polls until a ProcessDocumentResponse arrives.
 * Mirrors ProcessingJobResponse in backend/app/schemas/platform.py.
 */
export interface ProcessingJobResponse {
  status: 'queued' | 'running'
  job_id: string
  source: IntegrationMode
  simulated: boolean
  poll_url: string
}

/** Error body returned by every platform endpoint. Limit errors add `details`. */
export interface ApiErrorBody {
  error: { code: string; message: string; simulated: boolean; details?: ErrorDetails }
}

/** Extra facts about a limit error (rate limit, daily page quota, active jobs). */
export interface ErrorDetails {
  limit?: number
  used?: number
  requested?: number
  remaining?: number
  active?: number
  /** ISO 8601 UTC: when the daily page allowance starts again. */
  resets_at?: string
  retry_after_seconds?: number
}

/** GET /api/auth/me and POST /api/auth/login. */
export interface CurrentUser {
  username: string
  session_expires_at?: string | null
}

/** GET /api/account/usage. The day is a UTC calendar day. */
export interface AccountUsage {
  daily_page_limit: number
  pages_used: number
  pages_remaining: number
  resets_at: string
  active_jobs: number
  active_job_limit: number
}
