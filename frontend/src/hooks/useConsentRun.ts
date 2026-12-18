import { useCallback, useReducer, useState } from 'react'
import { currentLanguage } from '../i18n/i18n'
import { ApiError } from '../services/api'
import type { AiTask, AiTaskRequest } from '../types/aiTools'
import {
  CONSENT_CLOSED,
  consentedRequest,
  consentReducer,
  rememberedRequest,
  type AiRunDraft,
} from '../utils/aiTools'
import { isAiConsentRemembered, setAiConsentRemembered } from './useAiConsentMemory'

/**
 * Every AI run goes through this: `ask(draft)` opens the consent dialog, and the task is started
 * only when the user ticks the box and presses "Send and run". Nothing is sent otherwise.
 *
 * If the user once ticked "Don't ask me again in this browser" as well, later runs start straight
 * away with that consent (see useAiConsentMemory; the Privacy page turns asking back on).
 */
export function useConsentRun(start: (request: AiTaskRequest) => Promise<AiTask>) {
  const [flow, dispatch] = useReducer(consentReducer, CONSENT_CLOSED)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)

  async function run(request: AiTaskRequest) {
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

  function ask(draft: AiRunDraft) {
    setError(null)
    if (isAiConsentRemembered()) {
      if (!sending) void run(rememberedRequest(draft, currentLanguage()))
      return
    }
    dispatch({ type: 'ask', draft })
  }
  const agree = useCallback((agreed: boolean) => dispatch({ type: 'agree', agreed }), [])
  const remember = useCallback(
    (remembered: boolean) => dispatch({ type: 'remember', remember: remembered }),
    [],
  )
  const cancel = useCallback(() => dispatch({ type: 'cancel' }), [])

  async function confirm() {
    const request = consentedRequest(flow, currentLanguage())
    if (!request || sending) return
    if (flow.phase === 'asking' && flow.remember) setAiConsentRemembered(true)
    await run(request)
  }

  return {
    flow,
    sending,
    error,
    clearError: () => setError(null),
    ask,
    agree,
    remember,
    cancel,
    confirm,
  }
}

export type ConsentRun = ReturnType<typeof useConsentRun>
