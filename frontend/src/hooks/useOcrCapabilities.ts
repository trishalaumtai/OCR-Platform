import { useEffect, useState } from 'react'
import { ApiError, getOcrCapabilities } from '../services/api'
import type { OcrCapabilities } from '../types/ocr'

/** Loads GET /api/ocr/options once: supported formats, size limit, options, mock scenarios. */
export function useOcrCapabilities() {
  const [capabilities, setCapabilities] = useState<OcrCapabilities | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getOcrCapabilities(controller.signal)
      .then(setCapabilities)
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError(err instanceof ApiError ? err.message : 'Could not load processing options.')
      })
    return () => controller.abort()
  }, [])

  return { capabilities, error }
}
