import { useCallback, useMemo, useState, type ReactNode } from 'react'
import type { GoalInfo, ProcessDocumentResponse } from '../types/ocr'
import { OcrSessionContext, type OcrSession } from './ocrSessionContext'

export function OcrSessionProvider({ children }: { children: ReactNode }) {
  const [file, setFile] = useState<File | null>(null)
  const [response, setResponse] = useState<ProcessDocumentResponse | null>(null)
  const [goal, setGoal] = useState<GoalInfo | null>(null)

  const saveResult = useCallback(
    (nextFile: File, nextResponse: ProcessDocumentResponse, nextGoal: GoalInfo) => {
      setFile(nextFile)
      setResponse(nextResponse)
      setGoal(nextGoal)
    },
    [],
  )

  const clear = useCallback(() => {
    setFile(null)
    setResponse(null)
    setGoal(null)
  }, [])

  const value = useMemo<OcrSession>(
    () => ({ file, response, goal, saveResult, clear }),
    [file, response, goal, saveResult, clear],
  )
  return <OcrSessionContext.Provider value={value}>{children}</OcrSessionContext.Provider>
}
