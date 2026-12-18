/**
 * The only module that talks to the platform backend. Components call these
 * functions and never use fetch() or build URLs themselves.
 *
 * Every request carries the backend's HttpOnly session cookie (`credentials: 'include'`): it is how
 * the backend knows which stored documents belong to this browser. The page never reads it.
 */
import { currentLanguage } from '../i18n/i18n'
import { getExportRepeats } from '../utils/exportRepeats'
import { getExportStyle, STYLED_FORMATS } from '../utils/exportStyle'
import { withPlainText } from '../utils/inlineMarkup'
import { isPdfFile } from '../utils/pdfPassword'
import type {
  AccountUsage,
  ApiErrorBody,
  BatchDetail,
  BatchExportFormat,
  BatchSummary,
  CurrentUser,
  ErrorDetails,
  ExpertOverrides,
  ExportFormat,
  ExportJob,
  ExtractionGoal,
  FieldCorrections,
  FieldRequest,
  HealthResponse,
  OcrCapabilities,
  PictureOptions,
  ProcessDocumentResponse,
  ProcessingJobResponse,
  ReviewedFields,
  StoredDocument,
} from '../types/ocr'
import type { AiTask, AiTaskRequest, SuggestionStatus } from '../types/aiTools'
import type {
  AssistantChatRequest,
  AssistantChatResponse,
  AssistantStatus,
} from '../types/assistant'

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000/api'
).replace(/\/+$/, '')

/** An error with a message that is safe and useful to show to the user. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  /** Limit errors: the numbers behind the message (remaining pages, reset time, ...). */
  readonly details?: ErrorDetails

  constructor(status: number, code: string, message: string, details?: ErrorDetails) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }

  /** True when the backend could not be reached at all (no HTTP response). */
  get isNetworkError(): boolean {
    return this.status === 0
  }
}

function isApiErrorBody(body: unknown): body is ApiErrorBody {
  return (
    typeof body === 'object' &&
    body !== null &&
    'error' in body &&
    typeof (body as ApiErrorBody).error?.message === 'string'
  )
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_BASE_URL}${path}`, { credentials: 'include', ...init })
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause
    throw new ApiError(
      0,
      'network_error',
      `Cannot reach the platform backend at ${API_BASE_URL}. Check that it is running.`,
    )
  }
}

/** Fired when the backend says the session is gone (expired, signed out elsewhere, disabled). */
export const SIGNED_OUT_EVENT = 'ocr:signed-out'

async function throwIfFailed(response: Response): Promise<void> {
  if (response.ok) return
  const body: unknown = await response.json().catch(() => null)
  if (isApiErrorBody(body)) {
    const { code, message, details } = body.error
    if (code === 'auth_required' || code === 'account_disabled') {
      window.dispatchEvent(new CustomEvent(SIGNED_OUT_EVENT, { detail: code }))
    }
    throw new ApiError(response.status, code, message, details)
  }
  throw new ApiError(response.status, 'http_error', `Request failed (HTTP ${response.status}).`)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init)
  await throwIfFailed(response)
  const body: unknown = await response.json().catch(() => null)
  if (body === null) {
    throw new ApiError(
      response.status,
      'invalid_response',
      'The backend returned an unreadable response.',
    )
  }
  return body as T
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>('/health', { signal })
}

export function getOcrCapabilities(signal?: AbortSignal): Promise<OcrCapabilities> {
  return request<OcrCapabilities>('/ocr/options', { signal })
}

export interface ProcessDocumentRequest {
  goal: ExtractionGoal
  /** Only when the backend enables Advanced settings. */
  expert?: ExpertOverrides
  /** key_information goal only: the document type and the user's own fields. */
  fields?: FieldRequest
  /** "Additional options": only the ticked ones are sent (they can only turn options on). */
  pictures?: PictureOptions
  /**
   * The password of a password-protected PDF, used once by the server to unlock it. Sent only
   * with a PDF; never stored here.
   */
  pdfPassword?: string
}

/** Adds the PDF password (PDFs only: a password is never sent with any other file). */
function appendPdfPassword(form: FormData, file: File, password?: string) {
  if (password && isPdfFile(file)) form.append('pdf_password', password)
}

/** Adds the key-information form fields (only for that goal; the server ignores them otherwise). */
function appendFieldRequest(form: FormData, goal: ExtractionGoal, fields?: FieldRequest) {
  if (goal !== 'key_information' || !fields) return
  form.append('field_category', fields.category)
  for (const label of fields.custom_fields) form.append('custom_field', label)
}

/**
 * Adds the ticked picture options. An Advanced setting for the same option (expert mode) wins, so
 * the server never receives the field twice.
 */
function appendPictureOptions(form: FormData, pictures?: PictureOptions, expert?: ExpertOverrides) {
  if (pictures?.extract_pictures) form.append('extract_pictures', 'true')
  if (pictures?.describe_pictures && expert?.describe_pictures === undefined)
    form.append('describe_pictures', 'true')
}

/** The ticked picture options as batch body fields (nothing when none is ticked). */
export function pictureBody(pictures?: PictureOptions): Partial<PictureOptions> {
  return {
    ...(pictures?.extract_pictures ? { extract_pictures: true } : {}),
    ...(pictures?.describe_pictures ? { describe_pictures: true } : {}),
  }
}

// ── Sign-in and usage ─────────────────────────────────────────────────────

/** The signed-in user, or null when not signed in (no error event: this is how the app starts). */
export async function getCurrentUser(signal?: AbortSignal): Promise<CurrentUser | null> {
  const response = await send('/auth/me', { signal })
  if (response.status === 401) {
    // Release the unread body, or the browser keeps the request open (it never counts as finished).
    await response.body?.cancel()
    return null
  }
  await throwIfFailed(response)
  return (await response.json()) as CurrentUser
}

export function signIn(username: string, password: string): Promise<CurrentUser> {
  return request<CurrentUser>('/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
}

export async function signOut(): Promise<void> {
  await throwIfFailed(await send('/auth/logout', { method: 'POST' }))
}

export function getUsage(signal?: AbortSignal): Promise<AccountUsage> {
  return request<AccountUsage>('/account/usage', { signal })
}

export interface ProcessDocumentOptions {
  /**
   * Sent as Idempotency-Key. Reuse it when retrying the same submission (e.g. after a timeout):
   * if the first attempt reached the server, its job is returned instead of starting another.
   */
  idempotencyKey?: string
  /** Abort from outside, e.g. the user pressed Cancel. Rejects with an AbortError. */
  signal?: AbortSignal
  /** Give up after this many milliseconds. Rejects with ApiError code 'timeout'. */
  timeoutMs?: number
  /** Long documents: called with 'queued' / 'running' while the background job is polled. */
  onJobStatus?: (status: ProcessingJobResponse['status']) => void
  /** Time between job polls (tests use a small value). */
  pollIntervalMs?: number
}

/** How long to keep polling a background job before giving up (the service's own limit is 30 min). */
const JOB_TIMEOUT_MS = 35 * 60 * 1000
const JOB_POLL_INTERVAL_MS = 1500

export function isProcessingJobResponse(body: unknown): body is ProcessingJobResponse {
  if (typeof body !== 'object' || body === null) return false
  const b = body as Partial<ProcessingJobResponse>
  return (b.status === 'queued' || b.status === 'running') && typeof b.job_id === 'string'
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(new DOMException('Aborted', 'AbortError'))
    const timer = setTimeout(resolve, ms)
    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new DOMException('Aborted', 'AbortError'))
      },
      { once: true },
    )
  })
}

/** Extra time on top of the backend's OCR timeout: the upload itself, and the backend's own 504 reply. */
const TIMEOUT_GRACE_SECONDS = 30
const TIMEOUT_OVERRIDE_SECONDS = Number(import.meta.env.VITE_PROCESS_TIMEOUT_SECONDS) || null

/**
 * How long the browser waits for /ocr/process: the backend's OCR timeout plus a grace period,
 * so the backend's clear "the OCR service timed out" (504) arrives before the browser gives up.
 * VITE_PROCESS_TIMEOUT_SECONDS overrides it.
 */
export function processTimeoutMs(
  backendTimeoutSeconds: number | undefined,
  overrideSeconds: number | null = TIMEOUT_OVERRIDE_SECONDS,
): number {
  if (overrideSeconds && overrideSeconds > 0) return overrideSeconds * 1000
  const backend =
    typeof backendTimeoutSeconds === 'number' && backendTimeoutSeconds > 0
      ? backendTimeoutSeconds
      : 120 // the backend's default, if an older backend does not report it
  return (backend + TIMEOUT_GRACE_SECONDS) * 1000
}

/** A light structural check, so a broken backend response fails here with a clear message, not deep in the UI. */
export function isProcessDocumentResponse(body: unknown): body is ProcessDocumentResponse {
  if (typeof body !== 'object' || body === null) return false
  const b = body as Partial<ProcessDocumentResponse>
  return (
    b.status === 'completed' &&
    typeof b.job_id === 'string' &&
    typeof b.uploaded_file?.filename === 'string' &&
    typeof b.result === 'object' &&
    b.result !== null &&
    typeof b.result.page_count === 'number' &&
    Array.isArray(b.result.pages) &&
    Array.isArray(b.result.warnings) &&
    b.result.pages.every((page) => Array.isArray(page?.elements))
  )
}

export async function processDocument(
  file: File,
  { goal, expert, fields, pictures, pdfPassword }: ProcessDocumentRequest,
  {
    signal,
    timeoutMs,
    onJobStatus,
    pollIntervalMs = JOB_POLL_INTERVAL_MS,
    idempotencyKey,
  }: ProcessDocumentOptions = {},
): Promise<ProcessDocumentResponse> {
  const form = new FormData()
  form.append('document', file)
  form.append('goal', goal)
  appendFieldRequest(form, goal, fields)
  appendPictureOptions(form, pictures, expert)
  appendPdfPassword(form, file, pdfPassword)
  for (const [key, value] of Object.entries(expert ?? {})) {
    if (value !== undefined) form.append(key, String(value))
  }

  // One controller aborted by either the caller's signal or our timer.
  const controller = new AbortController()
  const forwardAbort = () => controller.abort()
  if (signal?.aborted) controller.abort()
  signal?.addEventListener('abort', forwardAbort)
  let timedOut = false
  const timer =
    timeoutMs === undefined
      ? undefined
      : setTimeout(() => {
          timedOut = true
          controller.abort()
        }, timeoutMs)

  try {
    // No Content-Type header: the browser sets multipart/form-data with the boundary itself.
    let body = await request<unknown>('/ocr/process', {
      method: 'POST',
      body: form,
      signal: controller.signal,
      headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
    })
    if (isProcessingJobResponse(body)) {
      // Long document: the upload is done, so the upload timeout no longer applies. Poll the job.
      clearTimeout(timer)
      body = await pollJob(body, controller.signal, onJobStatus, pollIntervalMs)
    }
    if (!isProcessDocumentResponse(body)) {
      throw new ApiError(
        200,
        'invalid_response',
        'The backend returned a result in an unexpected format.',
      )
    }
    return withPlainText(body)
  } catch (error) {
    if (timedOut) {
      throw new ApiError(
        0,
        'timeout',
        `No response after ${Math.round((timeoutMs ?? 0) / 1000)} seconds, so the request was stopped. The server may be busy; please try again.`,
      )
    }
    throw error
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', forwardAbort)
  }
}

// ── Stored documents ("My documents") ─────────────────────────────────────
// The backend keeps each document, its result and the reviewer's corrections for this browser
// until it expires (24 h by default) or is deleted.

const jobPath = (jobId: string) => `/ocr/jobs/${encodeURIComponent(jobId)}`

export function listDocuments(signal?: AbortSignal): Promise<StoredDocument[]> {
  return request<StoredDocument[]>('/ocr/jobs', { signal })
}

/** A stored result, e.g. after a page reload. Waits (polls) if the document is still processing. */
export async function getDocument(
  jobId: string,
  {
    signal,
    onJobStatus,
    pollIntervalMs = JOB_POLL_INTERVAL_MS,
  }: Pick<ProcessDocumentOptions, 'signal' | 'onJobStatus' | 'pollIntervalMs'> = {},
): Promise<ProcessDocumentResponse> {
  const controller = new AbortController()
  const forwardAbort = () => controller.abort()
  if (signal?.aborted) controller.abort()
  signal?.addEventListener('abort', forwardAbort)
  try {
    let body = await request<unknown>(jobPath(jobId), { signal: controller.signal })
    if (isProcessingJobResponse(body)) {
      body = await pollJob(body, controller.signal, onJobStatus, pollIntervalMs)
    }
    if (!isProcessDocumentResponse(body)) {
      throw new ApiError(
        200,
        'invalid_response',
        'The backend returned a result in an unexpected format.',
      )
    }
    return withPlainText(body)
  } finally {
    signal?.removeEventListener('abort', forwardAbort)
  }
}

/** The original uploaded file of a stored document (for the preview). */
export async function getDocumentFile(
  response: ProcessDocumentResponse,
  signal?: AbortSignal,
): Promise<File> {
  const reply = await send(`${jobPath(response.job_id)}/file`, { signal })
  await throwIfFailed(reply)
  const { filename, content_type } = response.uploaded_file
  return new File([await reply.blob()], filename, {
    type: content_type ?? reply.headers.get('content-type') ?? '',
  })
}

/** Puts a failed document back in the queue (same file and options; not charged again). */
export function retryDocument(jobId: string): Promise<ProcessingJobResponse> {
  return request<ProcessingJobResponse>(`${jobPath(jobId)}/retry`, { method: 'POST' })
}

// ── Batches ───────────────────────────────────────────────────────────────
// A batch is several documents with one goal. Each file is uploaded on its own (two at a time, see
// services/batchUploads.ts); the server queues them and processes a few at a time.

const batchPath = (batchId: string) => `/ocr/batches/${encodeURIComponent(batchId)}`

export function createBatch({
  fields,
  pictures,
  ...body
}: {
  goal: ExtractionGoal
  planned_documents: number
  /** key_information goal only: every document of the batch uses it. */
  fields?: FieldRequest
  /** "Additional options" for every document of the batch. */
  pictures?: PictureOptions
  /** This batch is part part_number of part_count of a split selection. */
  part_number?: number
  part_count?: number
}): Promise<BatchSummary> {
  const fieldBody =
    body.goal === 'key_information' && fields
      ? { field_category: fields.category, custom_fields: fields.custom_fields }
      : {}
  return request<BatchSummary>('/ocr/batches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, ...fieldBody, ...pictureBody(pictures) }),
  })
}

export function listBatches(signal?: AbortSignal): Promise<BatchSummary[]> {
  return request<BatchSummary[]>('/ocr/batches', { signal })
}

export function getBatch(batchId: string, signal?: AbortSignal): Promise<BatchDetail> {
  return request<BatchDetail>(batchPath(batchId), { signal })
}

/** No more files will be added (some may have been refused): the batch can count as finished. */
export function finishBatchUploads(batchId: string): Promise<BatchSummary> {
  return request<BatchSummary>(`${batchPath(batchId)}/uploads-finished`, { method: 'POST' })
}

/**
 * Clears the batch history: every finished batch leaves the list; its documents are kept (still
 * in My documents). Batches still uploading or processing stay. Returns how many were removed.
 */
export async function clearBatchHistory(): Promise<number> {
  const response = await send('/ocr/batches', { method: 'DELETE' })
  await throwIfFailed(response)
  return ((await response.json()) as { cleared: number }).cleared
}

export async function deleteBatch(batchId: string): Promise<void> {
  await throwIfFailed(await send(batchPath(batchId), { method: 'DELETE' }))
}

/**
 * Uploads one file into a batch and returns as soon as the server has queued it (HTTP 202); it
 * does not wait for OCR. The batch's goal applies. Reuse `idempotencyKey` when sending the same
 * file again, so a retried upload never creates (or charges) a second document.
 */
export async function uploadToBatch(
  file: File,
  batchId: string,
  {
    idempotencyKey,
    signal,
    pdfPassword,
  }: { idempotencyKey: string; signal?: AbortSignal; pdfPassword?: string },
): Promise<ProcessingJobResponse | ProcessDocumentResponse> {
  const form = new FormData()
  form.append('document', file)
  form.append('batch_id', batchId)
  appendPdfPassword(form, file, pdfPassword)
  return request<ProcessingJobResponse | ProcessDocumentResponse>('/ocr/process', {
    method: 'POST',
    body: form,
    signal,
    headers: { 'Idempotency-Key': idempotencyKey },
  })
}

/** Deletes the document, its result and its corrections now. */
export async function deleteDocument(jobId: string): Promise<void> {
  await throwIfFailed(await send(jobPath(jobId), { method: 'DELETE' }))
}

/**
 * Replaces the document's saved corrections. `keepalive` lets the request finish while the page
 * is being closed (the body is tiny).
 */
export async function saveCorrections(
  jobId: string,
  corrections: Record<string, string>,
  { keepalive = false }: { keepalive?: boolean } = {},
): Promise<void> {
  const reply = await send(`${jobPath(jobId)}/corrections`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ corrections }),
    keepalive,
  })
  await throwIfFailed(reply)
}

// ── Key information ───────────────────────────────────────────────────────
// Found by rules on the server (no AI). The rule output is never changed; the user's edits are
// stored beside it and every answer is the reviewed view (corrections applied).

/** Finds key information in a finished document (any goal); replaces an earlier extraction. */
export function extractFields(
  jobId: string,
  fields: FieldRequest,
  signal?: AbortSignal,
): Promise<ReviewedFields> {
  return request<ReviewedFields>(`${jobPath(jobId)}/fields/extract`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ category: fields.category, custom_fields: fields.custom_fields }),
    signal,
  })
}

/** Replaces the document's field corrections as a whole. Returns the reviewed fields. */
export function saveFieldCorrections(
  jobId: string,
  corrections: FieldCorrections,
): Promise<ReviewedFields> {
  return request<ReviewedFields>(`${jobPath(jobId)}/fields/corrections`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ corrections }),
  })
}

// ── Comparing two documents ───────────────────────────────────────────────

// ── AI document tools ─────────────────────────────────────────────────────
// Run in the background on the server. Document text is sent to the model only for a request
// with `consent: true`, which the UI sets only after the user confirms the consent dialog.

const aiPath = (jobId: string) => `${jobPath(jobId)}/ai`
const aiTaskPath = (jobId: string, taskId: string) =>
  `${aiPath(jobId)}/${encodeURIComponent(taskId)}`

/** Starts an AI task (HTTP 202). Rejects with e.g. consent_required, ai_limit, document_too_long. */
export function startAiTask(jobId: string, body: AiTaskRequest): Promise<AiTask> {
  if (body.consent !== true) {
    // Never reached through the UI; a last guard so no request goes out without consent.
    return Promise.reject(
      new ApiError(0, 'consent_required', 'Confirm that the document text may be sent first.'),
    )
  }
  return request<AiTask>(aiPath(jobId), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

/** This document's AI tasks, newest first. */
export function listAiTasks(jobId: string, signal?: AbortSignal): Promise<AiTask[]> {
  return request<AiTask[]>(aiPath(jobId), { signal })
}

export function getAiTask(jobId: string, taskId: string, signal?: AbortSignal): Promise<AiTask> {
  return request<AiTask>(aiTaskPath(jobId, taskId), { signal })
}

export async function deleteAiTask(jobId: string, taskId: string): Promise<void> {
  await throwIfFailed(await send(aiTaskPath(jobId, taskId), { method: 'DELETE' }))
}

/** Records the user's decision on one suggestion (review and fields tools). */
export function setAiSuggestionStatus(
  jobId: string,
  taskId: string,
  suggestionId: string,
  status: Exclude<SuggestionStatus, 'pending'>,
): Promise<AiTask> {
  return request<AiTask>(
    `${aiTaskPath(jobId, taskId)}/suggestions/${encodeURIComponent(suggestionId)}`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    },
  )
}

// ── Exports ───────────────────────────────────────────────────────────────
// Every export file is made on the server from the stored result and the saved corrections, so
// callers save pending corrections first (OcrSession.flushCorrections).

/** A file received from the server, ready to be saved. */
export interface DownloadedFile {
  filename: string
  blob: Blob
}

/**
 * The file name from a Content-Disposition header: the RFC 5987 `filename*` (UTF-8, percent
 * encoded) when present, else the plain `filename`, else `fallback`. Path parts are dropped.
 */
export function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback
  let name: string | null = null
  const extended = /filename\*\s*=\s*([^']*)'[^']*'([^;]+)/i.exec(header)
  if (extended) {
    try {
      name = decodeURIComponent(extended[2].trim().replace(/^"|"$/g, ''))
    } catch {
      name = null
    }
  }
  if (!name) {
    const plain = /filename\s*=\s*("((?:[^"\\]|\\.)*)"|[^;]+)/i.exec(header)
    if (plain) name = (plain[2] ?? plain[1]).replace(/\\(.)/g, '$1').trim()
  }
  const base = name?.split(/[\\/]/).pop()?.trim()
  return base || fallback
}

async function fetchFile(path: string, fallbackName: string): Promise<DownloadedFile> {
  const reply = await send(path)
  await throwIfFailed(reply)
  return {
    filename: filenameFromDisposition(reply.headers.get('content-disposition'), fallbackName),
    blob: await reply.blob(),
  }
}

/** Saves a file through the browser's normal download (a temporary blob URL). */
export function saveFile({ filename, blob }: DownloadedFile): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  document.body.append(link)
  link.click()
  link.remove()
  // Give the browser a moment to start the download before the URL is released.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const exportsPath = '/ocr/exports'
const exportPath = (exportId: string) => `${exportsPath}/${encodeURIComponent(exportId)}`

/** The query of a single-document export. `table` (1-based) picks one table of a CSV export. */
function singleExportPath(jobId: string, format: ExportFormat, table?: number): string {
  // Labels inside the file ("Page 1 of 3", "Table 1") follow the interface language.
  const query = new URLSearchParams({ format, language: currentLanguage() })
  // The presentation preset (Professional, Minimal, Original) for Word, Excel and HTML.
  if (STYLED_FORMATS.includes(format)) query.set('style', getExportStyle())
  // Repeated headers, footers and logos are left out unless the user chose to keep them.
  if (getExportRepeats() === 'keep') query.set('repeats', 'keep')
  if (table !== undefined) query.set('table', String(table))
  return `${jobPath(jobId)}/export?${query}`
}

/** Fetches one document's export from the server (rejects with an ApiError, e.g. export_unavailable). */
export function fetchExport(
  jobId: string,
  format: ExportFormat,
  table?: number,
): Promise<DownloadedFile> {
  return fetchFile(singleExportPath(jobId, format, table), `document-ocr.${format}`)
}

/** Downloads one document's export (fetch with the session cookie, then save). Returns the file name. */
export async function downloadExport(
  jobId: string,
  format: ExportFormat,
  table?: number,
): Promise<string> {
  const file = await fetchExport(jobId, format, table)
  saveFile(file)
  return file.filename
}

/** Starts a multi-document ZIP: either the chosen documents or a whole batch. */
export function createExport(
  body: { format: BatchExportFormat } & (
    { job_ids: string[]; batch_id?: never } | { batch_id: string; job_ids?: never }
  ),
): Promise<ExportJob> {
  return request<ExportJob>(exportsPath, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...body,
      language: currentLanguage(),
      style: getExportStyle(),
      repeats: getExportRepeats(),
    }),
  })
}

/** The user's ZIP exports, newest first (only those of one batch when `batchId` is given). */
export function listExports(batchId?: string, signal?: AbortSignal): Promise<ExportJob[]> {
  const query = batchId ? `?${new URLSearchParams({ batch_id: batchId })}` : ''
  return request<ExportJob[]>(`${exportsPath}${query}`, { signal })
}

export function getExport(exportId: string, signal?: AbortSignal): Promise<ExportJob> {
  return request<ExportJob>(exportPath(exportId), { signal })
}

/** Where a finished ZIP is served (409 export_not_ready until it is done). */
export function exportDownloadUrl(exportId: string): string {
  return `${API_BASE_URL}${exportPath(exportId)}/download`
}

/**
 * Downloads a finished ZIP. Checks first that it is ready (so errors are shown in the page), then
 * lets the browser download it straight to disk: archives can be large, so they are never held in
 * memory as a blob. Returns the file name the server will use.
 */
export async function downloadExportZip(exportId: string): Promise<string> {
  const job = await getExport(exportId)
  if (job.status !== 'done') {
    throw new ApiError(409, 'export_not_ready', 'This export is not ready yet.')
  }
  const link = document.createElement('a')
  link.href = exportDownloadUrl(exportId)
  link.rel = 'noopener'
  link.download = '' // keep the server's file name (Content-Disposition)
  document.body.append(link)
  link.click()
  link.remove()
  return 'OCR_Batch_Results.zip'
}

export async function deleteExport(exportId: string): Promise<void> {
  await throwIfFailed(await send(exportPath(exportId), { method: 'DELETE' }))
}

// ── AI assistant ──────────────────────────────────────────────────────────
// The browser only ever talks to the platform backend; it never contacts the model server.

export function getAssistantStatus(signal?: AbortSignal): Promise<AssistantStatus> {
  return request<AssistantStatus>('/assistant/status', { signal })
}

/** Longer than the backend's default LLM_TIMEOUT_SECONDS (60 s), so its own 504 arrives first. */
const ASSISTANT_TIMEOUT_MS = 90_000

export async function sendAssistantMessage(
  body: AssistantChatRequest,
  signal?: AbortSignal,
): Promise<AssistantChatResponse> {
  const controller = new AbortController()
  const forwardAbort = () => controller.abort()
  signal?.addEventListener('abort', forwardAbort)
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, ASSISTANT_TIMEOUT_MS)
  try {
    const reply = await request<AssistantChatResponse>('/assistant/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    })
    if (typeof reply?.reply !== 'string') {
      throw new ApiError(200, 'invalid_response', 'The backend returned an unreadable response.')
    }
    return reply
  } catch (error) {
    if (timedOut) {
      throw new ApiError(0, 'assistant_timeout', 'The AI assistant took too long to answer.')
    }
    throw error
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', forwardAbort)
  }
}

/**
 * Polls GET /api/ocr/jobs/{job_id} until the result is ready (200) or an error arrives. Cancel
 * stops polling; the OCR service may still finish the job, but its result is not shown.
 */
async function pollJob(
  job: ProcessingJobResponse,
  signal: AbortSignal,
  onJobStatus: ProcessDocumentOptions['onJobStatus'],
  intervalMs: number,
): Promise<unknown> {
  const deadline = Date.now() + JOB_TIMEOUT_MS
  let current: unknown = job
  while (isProcessingJobResponse(current)) {
    onJobStatus?.(current.status)
    if (Date.now() > deadline) {
      throw new ApiError(
        0,
        'timeout',
        'The document is taking too long to process. Please try again later.',
      )
    }
    await sleep(intervalMs, signal)
    current = await request<unknown>(jobPath(job.job_id), { signal })
  }
  return current
}
