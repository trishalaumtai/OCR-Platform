import { useCallback, useEffect, useState } from 'react'
import { ApiError, getOcrCapabilities } from '../services/api'
import type { OcrCapabilities } from '../types/ocr'

/**
 * Loads GET /api/ocr/options: supported formats, size limit, goals, advanced options and
 * mock scenarios. `retry()` loads again, e.g. after the backend was started late.
 */
export function useOcrCapabilities() {
  const [capabilities, setCapabilities] = useState<OcrCapabilities | null>(null)
  /** null = no error; otherwise the API error (shown translated by its code), or 'unknown'. */
  const [error, setError] = useState<ApiError | 'unknown' | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    getOcrCapabilities(controller.signal)
      .then((result) => {
        setCapabilities(result)
        setError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError(err instanceof ApiError ? err : 'unknown')
      })
    return () => controller.abort()
  }, [attempt])

  const retry = useCallback(() => {
    setError(null)
    setAttempt((n) => n + 1)
  }, [])

  return { capabilities, error, retry }
}
