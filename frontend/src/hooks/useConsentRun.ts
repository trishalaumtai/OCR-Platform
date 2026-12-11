import { useCallback, useReducer, useState } from 'react'
import { currentLanguage } from '../i18n/i18n'
import { ApiError } from '../services/api'
import type { AiTask, AiTaskRequest } from '../types/aiTools'
import { CONSENT_CLOSED, consentedRequest, consentReducer, type AiRunDraft } from '../utils/aiTools'

/**
 * Every AI run goes through this: `ask(draft)` opens the consent dialog, and the task is started
 * only when the user ticks the box and presses "Send and run". Nothing is sent otherwise.
 */
export function useConsentRun(start: (request: AiTaskRequest) => Promise<AiTask>) {
  const [flow, dispatch] = useReducer(consentReducer, CONSENT_CLOSED)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)

  const ask = useCallback((draft: AiRunDraft) => {
    setError(null)
    dispatch({ type: 'ask', draft })
  }, [])
  const agree = useCallback((agreed: boolean) => dispatch({ type: 'agree', agreed }), [])
  const cancel = useCallback(() => dispatch({ type: 'cancel' }), [])

  async function confirm() {
    const request = consentedRequest(flow, currentLanguage())
    if (!request || sending) return
    setSending(true)
    try {
      await start(request)
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setSending(false)
      dispatch({ type: 'sent' })
    }
  }

  return { flow, sending, error, clearError: () => setError(null), ask, agree, cancel, confirm }
}

export type ConsentRun = ReturnType<typeof useConsentRun>
