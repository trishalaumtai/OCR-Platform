import { createContext, useContext } from 'react'
import type {
  ExpertOverrides,
  ExtractionGoal,
  GoalInfo,
  MockScenario,
  OcrCapabilities,
  ProcessDocumentResponse,
} from '../types/ocr'
import type { ElementEdits } from '../utils/edits'

/**
 * Where the current document is in its lifecycle.
 *
 *   idle --select--> ready --process--> processing --> completed
 *                      ^                    |      \-> failed --retry--> processing
 *   (remove: back to idle)    (cancel: back to ready)
 *
 * "Uploading" and "processing" are one state: fetch() cannot report upload progress
 * and the OCR service reports no progress either, so the UI shows an indeterminate
 * indicator rather than a made-up percentage.
 */
export type ProcessingStatus = 'idle' | 'ready' | 'processing' | 'completed' | 'failed'

/** What the user chose on the upload page. `goal: null` means "the backend's default goal". */
export interface ProcessingSettings {
  goal: ExtractionGoal | null
  expert: ExpertOverrides
  mockScenario: MockScenario
}

export interface ProcessingError {
  code: string
  message: string
  /** True when mock mode produced the failure on purpose (the "Processing failure" scenario). */
  simulated: boolean
  /** True when trying again might help (network, timeout, server errors); false for problems with the file. */
  retryable: boolean
}

export type ProcessOutcome = 'completed' | 'failed' | 'cancelled' | 'ignored'

/**
 * The document being worked on, in memory only. A browser refresh starts a new session:
 * documents and results are never written to localStorage or any other browser storage.
 */
export interface OcrSession {
  file: File | null
  status: ProcessingStatus
  settings: ProcessingSettings
  /** The latest successful response. Always belongs to `file`; cleared when the file changes or a run fails. */
  response: ProcessDocumentResponse | null
  /** The goal that produced `response` (settings may have changed since). */
  responseGoal: GoalInfo | null
  error: ProcessingError | null
  /**
   * The reviewer's corrections to `response`, keyed "page:element" (utils/edits.ts). The original
   * OCR output in `response` is never changed. Cleared whenever `response` changes.
   */
  edits: ElementEdits
  /** Zero-based page shown on the review page. Reset to 0 for each new result. */
  reviewPage: number
  /** 'queued' / 'running' while a long document is processed as a background job; else null. */
  jobStatus: 'queued' | 'running' | null

  selectFile: (file: File) => void
  removeFile: () => void
  updateSettings: (patch: Partial<ProcessingSettings>) => void
  /** Send the file to the backend. Resolves with what happened; never rejects. */
  process: (capabilities: OcrCapabilities) => Promise<ProcessOutcome>
  cancel: () => void
  dismissError: () => void
  /** Correct one element's text. Setting it back to the original text removes the edit. */
  editElement: (key: string, text: string) => void
  revertElement: (key: string) => void
  revertAllEdits: () => void
  setReviewPage: (pageIndex: number) => void
}

export const OcrSessionContext = createContext<OcrSession | null>(null)

export function useOcrSession(): OcrSession {
  const session = useContext(OcrSessionContext)
  if (!session) throw new Error('useOcrSession must be used inside <OcrSessionProvider>')
  return session
}
