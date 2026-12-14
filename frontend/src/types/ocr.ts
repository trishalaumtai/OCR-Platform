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

/** What the client wants from the document. The backend turns it into OCR settings. */
export type ExtractionGoal =
  'editable_copy' | 'text_only' | 'searchable_pdf' | 'tables' | 'key_information' | 'accessible'
export type ResultView = 'document' | 'text' | 'tables' | 'fields'
/**
 * A file the server can make from a finished document (GET /api/ocr/jobs/{job_id}/export). Every
 * export is generated on the server from the result plus the saved corrections. A goal lists its
 * preferred formats best first; the review page marks the first available one as "Recommended".
 */
export type ExportFormat =
  'docx' | 'pdf' | 'xlsx' | 'txt' | 'md' | 'csv' | 'json' | 'html' | 'tex' | 'images'
/** The eight everyday formats, shown first in the Export menu. */
export const MAIN_EXPORT_FORMATS: readonly ExportFormat[] = [
  'docx',
  'pdf',
  'xlsx',
  'txt',
  'md',
  'csv',
  'json',
  'html',
]
/** Formats for special uses, under "More formats" in the Export menu. */
export const MORE_EXPORT_FORMATS: readonly ExportFormat[] = ['tex', 'images']
/** Every export format, in the order the server lists them. */
export const EXPORT_FORMATS: readonly ExportFormat[] = [
  ...MAIN_EXPORT_FORMATS,
  ...MORE_EXPORT_FORMATS,
]
/** Formats of a multi-document ZIP: the same as for one document. */
export type BatchExportFormat = ExportFormat

/** Why the server cannot make a format for a document. A newer server may add codes. */
export type ExportUnavailableReason =
  | 'no_tables'
  | 'no_text'
  | 'no_positions'
  | 'original_missing'
  | 'unsupported_source'
  | 'table_not_found'
  | 'no_images'

/** One entry of ProcessDocumentResponse.exports. */
export interface ExportAvailability {
  format: ExportFormat
  available: boolean
  /** An ExportUnavailableReason when not available. */
  reason: string | null
}

export interface GoalInfo {
  id: ExtractionGoal
  label: string
  description: string
  result_view: ResultView
  export_formats: ExportFormat[]
  /** The picture options this goal sends (shown as "Goal default" in Advanced settings). */
  describe_pictures: boolean
  include_crops: boolean
  /** False for a goal that is shown but cannot be chosen yet (key_information). */
  available: boolean
  /** Why it cannot be chosen, e.g. "planned". */
  unavailable_reason: string | null
  /**
   * The upload offers "Extract pictures" and "Describe pictures" for this goal (every goal except
   * a searchable PDF). Missing from an older backend: not offered.
   */
  picture_options?: boolean
}

/**
 * The "Additional options" at upload. They can only turn picture handling on, on top of the
 * goal's own settings (sent as `extract_pictures` / `describe_pictures`).
 */
export interface PictureOptions {
  extract_pictures: boolean
  describe_pictures: boolean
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

/** Response of POST /api/ocr/process (HTTP 200). */
export interface ProcessDocumentResponse {
  /** Always 'completed' for a finished result; tells it apart from a future job handle. */
  status: 'completed'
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
  /**
   * Which formats the server can export for this document (in EXPORT_FORMATS order).
   * Missing from an older backend.
   */
  exports?: ExportAvailability[]
  /**
   * Key information found by the extraction rules, with the user's field corrections applied.
   * null (or missing, from an older backend) until it has been extracted.
   */
  fields?: ReviewedFields | null
}

// ── Key information (Priority 1 contract §1) ────────────────────────────────

/** Document types the key-information rules know, in the order they are offered. */
export const FIELD_CATEGORIES = [
  'general',
  'invoice',
  'receipt',
  'purchase_order',
  'financial',
  'application_form',
  'government_form',
  'custom',
] as const
export type FieldCategory = (typeof FIELD_CATEGORIES)[number]

/** Limits on the user's own fields (checked again on the server). */
export const MAX_CUSTOM_FIELDS = 20
export const MAX_CUSTOM_FIELD_CHARS = 60

/** What to look for: sent at upload (key_information goal) or to POST /fields/extract. */
export interface FieldRequest {
  category: FieldCategory
  custom_fields: string[]
}

export type FieldKind =
  | 'text'
  | 'name'
  | 'organisation'
  | 'date'
  | 'amount'
  | 'currency'
  | 'reference'
  | 'phone'
  | 'email'
  | 'address'
  | 'id_number'
  | 'percentage'

/** Where a value came from. Only the rules write "document"; corrections use the other three. */
export type FieldSource = 'document' | 'ai' | 'ai_inferred' | 'user'

export interface FieldValue {
  /** Text exactly as in the document (or as the user typed it). */
  value: string
  /** ISO date or plain decimal when unambiguous; else null. */
  normalized: string | null
  /** Zero-based page index, or null when the value has no place in the document. */
  page: number | null
  /** Zero-based element index on that page, or null. */
  element: number | null
  /** The source line or cell, or null. */
  evidence: string | null
  source: FieldSource
}

export interface ReviewedField {
  /** Catalogue key, or `custom:<n>` for the user's own fields. */
  key: string
  /** English label, or the custom field's own label. */
  label: string
  kind: FieldKind
  multiple: boolean
  status: 'found' | 'missing'
  /** The reviewed values (corrections applied). */
  values: FieldValue[]
  corrected: boolean
  /** What the rules found. */
  original_values: FieldValue[]
}

export const LINE_ITEM_COLUMNS = ['description', 'quantity', 'unit_price', 'amount'] as const
export type LineItemColumn = (typeof LINE_ITEM_COLUMNS)[number]

export type LineItemRow = Record<LineItemColumn, string | null> & {
  /** Zero-based page of the table the row came from. */
  page: number | null
  /** 1-based table number over the whole document (as in exports). */
  table: number | null
}

export interface ReviewedLineItems {
  columns: LineItemColumn[]
  rows: LineItemRow[]
  source: FieldSource
  corrected: boolean
}

/** A labelled line of a form ("Label: value") or a two-cell table row. Read-only. */
export interface FormField {
  id: string
  label: string
  value: string
  /** Zero-based page and element. */
  page: number
  element: number
  evidence: string
}

/**
 * A tick box read from the recognised text (a glyph such as ☐ or ☒, or [ ] / [x]). The user can
 * correct `checked`; a tick the OCR could not read may be missing altogether.
 */
export interface FormCheckbox {
  id: string
  label: string
  /** The question it answers, e.g. "Gender:", or null. */
  group: string | null
  /** The reviewed state (the user's correction applied). */
  checked: boolean
  page: number
  element: number
  evidence: string
  /** Missing from an older backend. */
  corrected?: boolean
  original_checked?: boolean
}

export interface ReviewedFields {
  category: FieldCategory
  custom_fields: string[]
  extracted_at: string
  method: string
  items: ReviewedField[]
  line_items: ReviewedLineItems | null
  /** Application, government and general forms; null for other types (missing: older backend). */
  form_fields?: FormField[] | null
  /** Null when none were found (missing: older backend). */
  checkboxes?: FormCheckbox[] | null
}

export type CheckboxCorrections = Record<string, { checked: boolean }>

/**
 * The user's field edits as sent to PUT /fields/corrections (it replaces the whole map):
 * `{"<field key>": {"values": [...]}, "line_items": {"rows": [...]},
 * "checkboxes": {"<id>": {"checked": true}}}`.
 */
export type FieldCorrections = Record<
  string,
  { values: FieldValue[] } | { rows: LineItemRow[] } | CheckboxCorrections
>

/** One entry of GET /api/ocr/jobs ("My documents"). Mirrors StoredDocument in the backend. */
export interface StoredDocument {
  job_id: string
  filename: string
  detected_format: string
  size_bytes: number
  goal: ExtractionGoal
  /** queued: waiting for a processing slot; processing: being read; then done or failed. */
  status: 'queued' | 'processing' | 'done' | 'failed'
  created_at: string
  expires_at: string
  /** Pages, as counted by the server (missing for documents stored by an older version). */
  pages?: number | null
  batch_id?: string | null
  started_at?: string | null
  completed_at?: string | null
  attempts?: number
  /** Failed documents: a stable code, and whether "Try again" is allowed. */
  error_code?: string | null
  retryable?: boolean
}

/** One batch's progress (GET /api/ocr/batches). Mirrors BatchSummary in the backend. */
export interface BatchSummary {
  batch_id: string
  goal: ExtractionGoal
  /** How many files the browser said it would upload. */
  planned_documents: number
  /** How many arrived. */
  documents: number
  pages: number
  size_bytes: number
  counts: { queued: number; processing: number; done: number; failed: number }
  /** Every document that is expected has finished (done or failed). */
  finished: boolean
  created_at: string
  expires_at: string
  /** Part of a selection split into several batches: "Batch 1 of 3". */
  part_number?: number | null
  part_count?: number | null
}

/** GET /api/ocr/batches/{batch_id}: the batch and its documents (no results). */
export interface BatchDetail extends BatchSummary {
  items: StoredDocument[]
}

/**
 * A multi-document ZIP built in the background (POST /api/ocr/exports). Progress is the number of
 * documents handled so far (completed + failed + skipped of total), never a guessed percentage.
 */
export interface ExportJob {
  export_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  format: BatchExportFormat
  batch_id: string | null
  total: number
  completed: number
  failed: number
  skipped: number
  created_at: string
  expires_at: string
  /** Set once the ZIP is ready. */
  download_url: string | null
  error_code: string | null
}

/** How the OCR service answered the backend's health check. */
export type OcrServiceState = 'ready' | 'degraded' | 'unreachable' | 'not_configured'

export interface HealthResponse {
  status: 'ok'
  service: string
  version: string
  environment: string
  live_service_configured: boolean
  live_service_auth_configured: boolean
  ocr_service: OcrServiceState
}

/** Response of GET /api/ocr/options. */
export interface OcrCapabilities {
  supported_extensions: string[]
  max_upload_mb: number
  goals: GoalInfo[]
  default_goal: ExtractionGoal
  /** When false, modes and engines are empty and Advanced settings are hidden. */
  expert_mode: boolean
  modes: OcrMode[]
  engines: OcrEngine[]
  /** How long the backend waits for the OCR service (OCR_REQUEST_TIMEOUT). */
  processing_timeout_seconds: number
  /** RETENTION_HOURS: stored documents are deleted this long after upload. */
  retention_hours: number
  /** Upload and batch limits (all set on the server). Optional: an older backend omits them. */
  max_pages_per_document?: number
  max_image_megapixels?: number
  max_files_per_batch?: number
  max_batch_size_mb?: number
  max_batch_pages?: number
  max_concurrent_uploads?: number
  max_job_attempts?: number
}

/**
 * HTTP 202 from POST /api/ocr/process (and GET /api/ocr/jobs/{job_id}) while a long document is
 * processed in the background (PDFs over 10 pages).
 * services/api.ts polls until a ProcessDocumentResponse arrives.
 * Mirrors ProcessingJobResponse in backend/app/schemas/platform.py.
 */
export interface ProcessingJobResponse {
  status: 'queued' | 'running'
  job_id: string
  poll_url: string
  batch_id?: string | null
}

/** Error body returned by every platform endpoint. Limit errors add `details`. */
export interface ApiErrorBody {
  error: { code: string; message: string; details?: ErrorDetails }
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
  /** too_many_pages: the document's page count. */
  pages?: number
  /** queue_full: documents waiting or being processed. */
  open?: number
  /** batch_limit_exceeded: which limit (batch_files, batch_size, batch_pages) and the batch so far. */
  kind?: 'batch_files' | 'batch_size' | 'batch_pages'
  current?: number
  /** image_too_large */
  limit_megapixels?: number
  megapixels?: number | null
  /** export_unavailable: the format asked for and why it cannot be made (ExportUnavailableReason). */
  format?: string
  reason?: string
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
  /** Documents waiting for a processing slot. */
  queued_jobs?: number
}

// ── Comparing two documents (POST /api/ocr/compare) ─────────────────────────

export interface ComparedDocument {
  job_id: string
  name: string
  pages: number
  goal: string
  completed_at: string | null
}

/** A line of one document; `page` is zero-based. */
export interface ComparedLine {
  page: number
  text: string
}

/** Part of a changed line, for word-level highlighting. */
export interface DiffSegment {
  op: 'equal' | 'insert' | 'delete'
  text: string
}

export type TextChange =
  | { op: 'equal'; count: number }
  | { op: 'added'; second: ComparedLine }
  | { op: 'removed'; first: ComparedLine }
  | { op: 'changed'; first: ComparedLine; second: ComparedLine; segments: DiffSegment[] }

/** A number that differs at the same place in a changed line. Pages are zero-based. */
export interface NumberChange {
  first: string
  second: string
  first_page: number
  second_page: number
  context: string
}

export interface DateChange extends NumberChange {
  first_normalized: string | null
  second_normalized: string | null
}

export type StructureKind =
  'pages' | 'headings' | 'tables' | 'pictures' | 'formulas' | 'table_shape'

/** `first`/`second` are counts, heading lists or shapes such as "3×4", depending on `kind`. */
export interface StructureChange {
  kind: StructureKind | string
  first: unknown
  second: unknown
  detail: string | null
}

export interface FieldChange {
  key: string
  label: string | { en: string; ms: string }
  first: string[]
  second: string[]
}

export interface ComparisonSummary {
  added: number
  removed: number
  changed: number
  unchanged: number
  numbers: number
  dates: number
  structure: number
}

/** Computed on demand by the server from both reviewed results; never stored. */
export interface Comparison {
  v: number
  first: ComparedDocument
  second: ComparedDocument
  identical: boolean
  summary: ComparisonSummary
  changes: TextChange[]
  numbers: NumberChange[]
  dates: DateChange[]
  structure: StructureChange[]
  /** Only when both documents have key information; only the fields that differ. */
  fields: FieldChange[] | null
  /** The documents were too long to compare completely, or the change list was cut short. */
  truncated: boolean
}
