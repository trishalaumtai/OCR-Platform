/**
 * The OCR session's state transitions, kept free of React so they can be unit-tested.
 * See ocrSessionContext.ts for the lifecycle diagram.
 */
import { ApiError } from '../services/api'
import type { GoalInfo, ProcessDocumentResponse, ReviewedFields } from '../types/ocr'
import { elementAtKey, isEditable, type ElementEdits } from '../utils/edits'
import type { ProcessingError, ProcessingSettings, ProcessingStatus } from './ocrSessionContext'

export interface State {
  file: File | null
  status: ProcessingStatus
  settings: ProcessingSettings
  response: ProcessDocumentResponse | null
  responseGoal: GoalInfo | null
  error: ProcessingError | null
  /** The reviewer's corrections to `response` (see utils/edits.ts). Always belong to `response`. */
  edits: ElementEdits
  /** Zero-based page shown on the review page (shared with the AI assistant's "this page"). */
  reviewPage: number
  /** Set while a long document is processed as a background job; null otherwise. */
  jobStatus: 'queued' | 'running' | null
}

export type Action =
  | { type: 'select'; file: File }
  | { type: 'remove' }
  | { type: 'settings'; patch: Partial<ProcessingSettings> }
  | { type: 'start' }
  | { type: 'succeed'; response: ProcessDocumentResponse; goal: GoalInfo }
  | { type: 'fail'; error: ProcessingError }
  | { type: 'cancelled' }
  | { type: 'dismissError' }
  | { type: 'editElement'; key: string; text: string }
  | { type: 'revertElement'; key: string }
  | { type: 'revertAllEdits' }
  | { type: 'reviewPage'; pageIndex: number }
  | { type: 'jobProgress'; status: 'queued' | 'running' }
  | { type: 'open'; file: File; response: ProcessDocumentResponse; goal: GoalInfo | null }
  | { type: 'forget'; jobId: string }
  | { type: 'fields'; jobId: string; fields: ReviewedFields }

export const INITIAL_STATE: State = {
  file: null,
  status: 'idle',
  settings: {
    goal: null,
    expert: {},
    fields: { category: 'general', custom_fields: [] },
    pictures: { extract_pictures: false, describe_pictures: false },
  },
  response: null,
  responseGoal: null,
  error: null,
  edits: {},
  reviewPage: 0,
  jobStatus: null,
}

/**
 * Every state change in one place, so the rules (e.g. "a new file clears the old result") can't drift.
 *
 * Events that make no sense in the current state are ignored (the same state is returned), e.g. a
 * late "succeed" after the user cancelled, or a second "start" while already processing. The
 * provider already guards against these; the reducer is the last line of defence.
 */
export function reducer(state: State, action: Action): State {
  const processing = state.status === 'processing'
  switch (action.type) {
    case 'select':
      // A new document never inherits the previous document's result or error.
      return {
        ...state,
        file: action.file,
        status: 'ready',
        response: null,
        responseGoal: null,
        error: null,
        edits: {},
        reviewPage: 0,
      }
    case 'remove':
      return {
        ...state,
        file: null,
        status: 'idle',
        response: null,
        responseGoal: null,
        error: null,
        edits: {},
        reviewPage: 0,
      }
    case 'settings':
      // Settings are locked while a request is running: the request already uses the old ones.
      if (processing) return state
      return { ...state, settings: { ...state.settings, ...action.patch } }
    case 'start':
      if (processing || !state.file) return state
      return {
        ...state,
        jobStatus: null,
        status: 'processing',
        response: null,
        responseGoal: null,
        error: null,
        edits: {},
        reviewPage: 0,
      }
    case 'succeed':
      if (!processing) return state
      return {
        ...state,
        jobStatus: null,
        status: 'completed',
        response: action.response,
        responseGoal: action.goal,
        edits: action.response.corrections ?? {},
        reviewPage: 0,
      }
    case 'open':
      // A stored document (My documents, or a reload): it becomes the current one, with its
      // saved corrections. The provider cancels any request in progress first.
      if (processing) return state
      return {
        ...state,
        file: action.file,
        status: 'completed',
        response: action.response,
        responseGoal: action.goal,
        error: null,
        edits: action.response.corrections ?? {},
        reviewPage: 0,
        jobStatus: null,
      }
    case 'forget':
      // The document was deleted: if it is the one on screen, drop it entirely.
      if (state.response?.job_id !== action.jobId) return state
      return { ...INITIAL_STATE, settings: state.settings }
    case 'fields':
      // Key information lives beside the result; the OCR result itself is untouched.
      if (state.response?.job_id !== action.jobId) return state
      return { ...state, response: { ...state.response, fields: action.fields } }
    case 'fail':
      if (!processing) return state
      return { ...state, jobStatus: null, status: 'failed', error: action.error }
    case 'cancelled':
      if (!processing) return state
      return { ...state, jobStatus: null, status: state.file ? 'ready' : 'idle' }
    case 'dismissError':
      return { ...state, status: state.file ? 'ready' : 'idle', error: null }
    case 'editElement': {
      // Only real, editable elements of the current result can be corrected.
      const element = state.response && elementAtKey(state.response.result, action.key)
      if (!element || !isEditable(element)) return state
      const { [action.key]: _previous, ...others } = state.edits
      // Typing the original text back is the same as undoing the edit.
      if (action.text === element.text) return { ...state, edits: others }
      return { ...state, edits: { ...others, [action.key]: action.text } }
    }
    case 'revertElement': {
      if (!(action.key in state.edits)) return state
      const { [action.key]: _removed, ...others } = state.edits
      return { ...state, edits: others }
    }
    case 'revertAllEdits':
      return Object.keys(state.edits).length === 0 ? state : { ...state, edits: {} }
    case 'jobProgress':
      if (!processing || state.jobStatus === action.status) return state
      return { ...state, jobStatus: action.status }
    case 'reviewPage':
      if (!state.response || action.pageIndex === state.reviewPage || action.pageIndex < 0)
        return state
      return { ...state, reviewPage: action.pageIndex }
  }
}

export function toProcessingError(error: unknown): ProcessingError {
  if (error instanceof ApiError) {
    return {
      code: error.code,
      message: error.message,
      details: error.details,
      // No response, a timeout, a server-side failure, or a short-lived limit (try again in a
      // moment): worth another try. Other 4xx, and today's page limit: something must change first.
      retryable:
        error.status === 0 ||
        error.status >= 500 ||
        error.code === 'invalid_response' ||
        (error.status === 429 && error.code !== 'daily_page_quota_exceeded'),
    }
  }
  return {
    code: 'unexpected',
    message: 'Something went wrong while processing the document.',
    retryable: true,
  }
}
