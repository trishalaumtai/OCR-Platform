import { createContext, useContext } from 'react'
import type {
  ErrorDetails,
  ExpertOverrides,
  ExtractionGoal,
  FieldRequest,
  GoalInfo,
  OcrCapabilities,
  PictureOptions,
  ProcessDocumentResponse,
  ReviewedFields,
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
  /** key_information goal: the document type and the user's own fields. */
  fields: FieldRequest
  /** "Additional options" (picture extraction and descriptions); sent only when the goal offers them. */
  pictures: PictureOptions
}

export interface ProcessingError {
  code: string
  message: string
  /** Limit errors: remaining pages, reset time, ... (see ErrorDetails). */
  details?: ErrorDetails
  /** True when trying again might help (network, timeout, server errors); false for problems with the file. */
  retryable: boolean
}

export type ProcessOutcome = 'completed' | 'failed' | 'cancelled' | 'ignored'

/** Whether the reviewer's corrections are stored on the server yet. */
export type CorrectionsSync = 'saved' | 'saving' | 'failed'

/**
 * The document being worked on. The backend stores each processed document, its result and the
 * reviewer's corrections for this browser (until they expire or are deleted), so a reload can
 * reopen it from `/review/{job_id}`. Nothing is written to localStorage or other browser storage.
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
  /** Corrections are saved to the server shortly after each change. */
  correctionsSync: CorrectionsSync

  selectFile: (file: File) => void
  removeFile: () => void
  updateSettings: (patch: Partial<ProcessingSettings>) => void
  /** Send the file to the backend. Resolves with what happened; never rejects. */
  process: (
    capabilities: OcrCapabilities,
    /** The password of a protected PDF: passed straight to the upload, never kept here. */
    options?: { pdfPassword?: string },
  ) => Promise<ProcessOutcome>
  cancel: () => void
  dismissError: () => void
  /** Correct one element's text. Setting it back to the original text removes the edit. */
  editElement: (key: string, text: string) => void
  revertElement: (key: string) => void
  revertAllEdits: () => void
  setReviewPage: (pageIndex: number) => void
  /**
   * Make a stored document the current one (cancels a request in progress). Rejects with the
   * ApiError if it cannot be loaded, e.g. 'job_not_found' once deleted or expired.
   */
  openDocument: (
    jobId: string,
    capabilities: OcrCapabilities | null,
    signal?: AbortSignal,
  ) => Promise<void>
  /** Delete a stored document now; if it is the current one, the session is cleared. */
  deleteDocument: (jobId: string) => Promise<void>
  /**
   * Save pending corrections now instead of after the usual delay; resolves once the server has
   * them (at once if nothing is pending). Exports call it first, because the server builds them
   * from the saved corrections. Rejects with the ApiError if they could not be saved.
   */
  flushCorrections: () => Promise<void>
  /**
   * The server's latest key information for a document (after an extraction or a field
   * correction). Ignored when that document is no longer the current one.
   */
  setFields: (jobId: string, fields: ReviewedFields) => void
}

export const OcrSessionContext = createContext<OcrSession | null>(null)

export function useOcrSession(): OcrSession {
  const session = useContext(OcrSessionContext)
  if (!session) throw new Error('useOcrSession must be used inside <OcrSessionProvider>')
  return session
}
