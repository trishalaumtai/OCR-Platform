import { useCallback, useEffect, useState } from 'react'
import { ApiError, getHealth } from '../services/api'
import type { HealthResponse } from '../types/ocr'

export type BackendStatus =
  | { state: 'checking' }
  | { state: 'online'; health: HealthResponse }
  | { state: 'offline'; code: string; message: string }

const POLL_INTERVAL_MS = 15_000

/** Polls GET /api/health so the header can show whether the backend is reachable. */
export function useBackendHealth() {
  const [status, setStatus] = useState<BackendStatus>({ state: 'checking' })
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function check() {
      try {
        const health = await getHealth(controller.signal)
        setStatus({ state: 'online', health })
      } catch (error) {
        if (controller.signal.aborted) return
        setStatus(
          error instanceof ApiError
            ? { state: 'offline', code: error.code, message: error.message }
            : { state: 'offline', code: 'unexpected', message: 'Unexpected error' },
        )
      }
    }

    void check()
    const timer = window.setInterval(() => void check(), POLL_INTERVAL_MS)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [refreshKey])

  const refresh = useCallback(() => setRefreshKey((key) => key + 1), [])
  return { status, refresh }
}
