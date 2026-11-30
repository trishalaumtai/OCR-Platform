import { createContext, useContext } from 'react'
import type { GoalInfo, ProcessDocumentResponse } from '../types/ocr'

/** The document being worked on and its latest OCR response. In memory only (lost on reload). */
export interface OcrSession {
  file: File | null
  response: ProcessDocumentResponse | null
  goal: GoalInfo | null
  saveResult: (file: File, response: ProcessDocumentResponse, goal: GoalInfo) => void
  clear: () => void
}

export const OcrSessionContext = createContext<OcrSession | null>(null)

export function useOcrSession(): OcrSession {
  const session = useContext(OcrSessionContext)
  if (!session) throw new Error('useOcrSession must be used inside <OcrSessionProvider>')
  return session
}
