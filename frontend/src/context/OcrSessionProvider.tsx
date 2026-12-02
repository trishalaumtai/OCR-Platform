import { useCallback, useEffect, useMemo, useReducer, useRef, type ReactNode } from 'react'
import { processDocument, processTimeoutMs } from '../services/api'
import type { OcrCapabilities } from '../types/ocr'
import {
  OcrSessionContext,
  type OcrSession,
  type ProcessingSettings,
  type ProcessOutcome,
} from './ocrSessionContext'
import { INITIAL_STATE, reducer, toProcessingError } from './sessionReducer'

export function OcrSessionProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, INITIAL_STATE)

  // Refs, not state: they must be up to date within the same click (double-click protection).
  const inFlight = useRef<AbortController | null>(null)
  const latestFile = useRef<File | null>(null)
  const latestSettings = useRef(state.settings)
  useEffect(() => {
    latestFile.current = state.file
    latestSettings.current = state.settings
  })

  const cancel = useCallback(() => {
    if (!inFlight.current) return
    inFlight.current.abort()
    inFlight.current = null
    dispatch({ type: 'cancelled' })
  }, [])

  const selectFile = useCallback(
    (file: File) => {
      cancel()
      dispatch({ type: 'select', file })
    },
    [cancel],
  )

  const removeFile = useCallback(() => {
    cancel()
    dispatch({ type: 'remove' })
  }, [cancel])

  const updateSettings = useCallback(
    (patch: Partial<ProcessingSettings>) => dispatch({ type: 'settings', patch }),
    [],
  )

  const dismissError = useCallback(() => dispatch({ type: 'dismissError' }), [])
  const editElement = useCallback(
    (key: string, text: string) => dispatch({ type: 'editElement', key, text }),
    [],
  )
  const revertElement = useCallback((key: string) => dispatch({ type: 'revertElement', key }), [])
  const revertAllEdits = useCallback(() => dispatch({ type: 'revertAllEdits' }), [])
  const setReviewPage = useCallback(
    (pageIndex: number) => dispatch({ type: 'reviewPage', pageIndex }),
    [],
  )

  const process = useCallback(async (capabilities: OcrCapabilities): Promise<ProcessOutcome> => {
    const file = latestFile.current
    // A request is already running: ignore the duplicate instead of sending it twice.
    if (!file || inFlight.current) return 'ignored'

    const settings = latestSettings.current
    const goalId = settings.goal ?? capabilities.default_goal
    const goal = capabilities.goals.find((g) => g.id === goalId)
    if (!goal) return 'ignored'

    const controller = new AbortController()
    inFlight.current = controller
    dispatch({ type: 'start' })
    try {
      const hasExpertValues = Object.values(settings.expert).some((v) => v !== undefined)
      const response = await processDocument(
        file,
        {
          goal: goal.id,
          mockScenario: capabilities.mock_scenarios.length > 0 ? settings.mockScenario : undefined,
          expert: capabilities.expert_mode && hasExpertValues ? settings.expert : undefined,
        },
        {
          signal: controller.signal,
          timeoutMs: processTimeoutMs(capabilities.processing_timeout_seconds),
          onJobStatus: (jobStatus) => {
            if (inFlight.current === controller)
              dispatch({ type: 'jobProgress', status: jobStatus })
          },
        },
      )
      // Cancelled (or the file replaced) while waiting: drop the late answer.
      if (inFlight.current !== controller) return 'cancelled'
      dispatch({ type: 'succeed', response, goal })
      return 'completed'
    } catch (error) {
      if (inFlight.current !== controller) return 'cancelled'
      dispatch({ type: 'fail', error: toProcessingError(error) })
      return 'failed'
    } finally {
      if (inFlight.current === controller) inFlight.current = null
    }
  }, [])

  // Warn before a refresh or tab close would throw away a request in progress or the reviewer's
  // corrections (they live in memory only).
  const hasEdits = Object.keys(state.edits).length > 0
  useEffect(() => {
    if (state.status !== 'processing' && !hasEdits) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [state.status, hasEdits])

  // Abort any request if the whole app unmounts.
  useEffect(() => () => inFlight.current?.abort(), [])

  const value = useMemo<OcrSession>(
    () => ({
      ...state,
      selectFile,
      removeFile,
      updateSettings,
      process,
      cancel,
      dismissError,
      editElement,
      revertElement,
      revertAllEdits,
      setReviewPage,
    }),
    [
      state,
      selectFile,
      removeFile,
      updateSettings,
      process,
      cancel,
      dismissError,
      editElement,
      revertElement,
      revertAllEdits,
      setReviewPage,
    ],
  )
  return <OcrSessionContext.Provider value={value}>{children}</OcrSessionContext.Provider>
}
