/**
 * The only module that talks to the platform backend. Components call these
 * functions and never use fetch() or build URLs themselves.
 */
import type {
  ApiErrorBody,
  ExpertOverrides,
  ExtractionGoal,
  HealthResponse,
  MockScenario,
  OcrCapabilities,
  ProcessDocumentResponse,
} from '../types/ocr'

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000/api'
).replace(/\/+$/, '')

/** An error with a message that is safe and useful to show to the user. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly simulated: boolean

  constructor(status: number, code: string, message: string, simulated = false) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.simulated = simulated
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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, init)
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause
    throw new ApiError(
      0,
      'network_error',
      `Cannot reach the platform backend at ${API_BASE_URL}. Check that it is running.`,
    )
  }

  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    if (isApiErrorBody(body)) {
      const { code, message, simulated } = body.error
      throw new ApiError(response.status, code, message, simulated)
    }
    throw new ApiError(response.status, 'http_error', `Request failed (HTTP ${response.status}).`)
  }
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
  /** Only when the backend has EXPERT_MODE=true. */
  expert?: ExpertOverrides
}

export function processDocument(
  file: File,
  { goal, mockScenario, expert }: ProcessDocumentRequest,
  signal?: AbortSignal,
): Promise<ProcessDocumentResponse> {
  const form = new FormData()
  form.append('document', file)
  form.append('goal', goal)
  if (mockScenario) form.append('mock_scenario', mockScenario)
  for (const [key, value] of Object.entries(expert ?? {})) {
    if (value !== undefined) form.append(key, String(value))
  }
  // No Content-Type header: the browser sets multipart/form-data with the boundary itself.
  return request<ProcessDocumentResponse>('/ocr/process', { method: 'POST', body: form, signal })
}
