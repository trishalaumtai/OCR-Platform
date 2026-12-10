/**
 * The only module that talks to the platform backend. Components call these
 * functions and never use fetch() or build URLs themselves.
 *
 * Every request carries the backend's HttpOnly session cookie (`credentials: 'include'`): it is how
 * the backend knows which stored documents belong to this browser. The page never reads it.
 */
import type {
  AccountUsage,
  ApiErrorBody,
  BatchDetail,
  BatchSummary,
  CurrentUser,
  ErrorDetails,
  ExpertOverrides,
  ExtractionGoal,
  HealthResponse,
  MockScenario,
  OcrCapabilities,
  ProcessDocumentResponse,
  ProcessingJobResponse,
  StoredDocument,
} from '../types/ocr'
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
  readonly simulated: boolean
  /** Limit errors: the numbers behind the message (remaining pages, reset time, ...). */
  readonly details?: ErrorDetails

  constructor(
    status: number,
    code: string,
    message: string,
    simulated = false,
    details?: ErrorDetails,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.simulated = simulated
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
    const { code, message, simulated, details } = body.error
    if (code === 'auth_required' || code === 'account_disabled') {
      window.dispatchEvent(new CustomEvent(SIGNED_OUT_EVENT, { detail: code }))
    }
    throw new ApiError(response.status, code, message, simulated, details)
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
  /** Development only. */
  mockScenario?: MockScenario
  /** Only when the backend enables Advanced settings. */
  expert?: ExpertOverrides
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
    (b.source === 'mock' || b.source === 'live') &&
    typeof b.simulated === 'boolean' &&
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
  { goal, mockScenario, expert }: ProcessDocumentRequest,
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
  if (mockScenario) form.append('mock_scenario', mockScenario)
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
    return body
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
    return body
  } finally {
    signal?.removeEventListener('abort', forwardAbort)
  }
}

/** The original uploaded file of a stored document (for the preview and the searchable PDF). */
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

export function createBatch(body: {
  goal: ExtractionGoal
  planned_documents: number
  mock_scenario?: MockScenario
}): Promise<BatchSummary> {
  return request<BatchSummary>('/ocr/batches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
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
  { idempotencyKey, signal }: { idempotencyKey: string; signal?: AbortSignal },
): Promise<ProcessingJobResponse | ProcessDocumentResponse> {
  const form = new FormData()
  form.append('document', file)
  form.append('batch_id', batchId)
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
