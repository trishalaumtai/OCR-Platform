/**
 * The OCR session's state transitions, kept free of React so they can be unit-tested.
 * See ocrSessionContext.ts for the lifecycle diagram.
 */
import { ApiError } from '../services/api'
import type { GoalInfo, ProcessDocumentResponse } from '../types/ocr'
import type { ProcessingError, ProcessingSettings, ProcessingStatus } from './ocrSessionContext'

export interface State {
  file: File | null
  status: ProcessingStatus
  settings: ProcessingSettings
  response: ProcessDocumentResponse | null
  responseGoal: GoalInfo | null
  error: ProcessingError | null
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

export const INITIAL_STATE: State = {
  file: null,
  status: 'idle',
  settings: { goal: null, expert: {}, mockScenario: 'standard' },
  response: null,
  responseGoal: null,
  error: null,
}

/** Every state change in one place, so the rules (e.g. "a new file clears the old result") can't drift. */
export function reducer(state: State, action: Action): State {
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
      }
    case 'remove':
      return {
        ...state,
        file: null,
        status: 'idle',
        response: null,
        responseGoal: null,
        error: null,
      }
    case 'settings':
      return { ...state, settings: { ...state.settings, ...action.patch } }
    case 'start':
      return { ...state, status: 'processing', response: null, responseGoal: null, error: null }
    case 'succeed':
      return { ...state, status: 'completed', response: action.response, responseGoal: action.goal }
    case 'fail':
      return { ...state, status: 'failed', error: action.error }
    case 'cancelled':
      return { ...state, status: state.file ? 'ready' : 'idle' }
    case 'dismissError':
      return { ...state, status: state.file ? 'ready' : 'idle', error: null }
  }
}

export function toProcessingError(error: unknown): ProcessingError {
  if (error instanceof ApiError) {
    return {
      code: error.code,
      message: error.message,
      simulated: error.simulated,
      // No response, a timeout, or a server-side failure: worth another try. 4xx: the file or options need changing.
      retryable: error.status === 0 || error.status >= 500 || error.code === 'invalid_response',
    }
  }
  return {
    code: 'unexpected',
    message: 'Something went wrong while processing the document.',
    simulated: false,
    retryable: true,
  }
}
