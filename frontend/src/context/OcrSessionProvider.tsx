import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  deleteDocument as deleteStoredDocument,
  getDocument,
  getDocumentFile,
  processDocument,
  processTimeoutMs,
  saveCorrections,
} from '../services/api'
import type { OcrCapabilities } from '../types/ocr'
import type { ElementEdits } from '../utils/edits'
import {
  OcrSessionContext,
  type CorrectionsSync,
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

  const openDocument = useCallback(
    async (jobId: string, capabilities: OcrCapabilities | null, signal?: AbortSignal) => {
      const response = await getDocument(jobId, { signal })
      const file = await getDocumentFile(response, signal)
      if (signal?.aborted) return
      cancel()
      const goal = capabilities?.goals.find((g) => g.id === response.goal) ?? null
      dispatch({ type: 'open', file, response, goal })
    },
    [cancel],
  )

  const deleteDocument = useCallback(async (jobId: string) => {
    await deleteStoredDocument(jobId)
    dispatch({ type: 'forget', jobId })
  }, [])

  // ── Corrections: saved to the server shortly after each change ──────────────
  // `saved` is what the server has for the current document; a new result starts in sync.
  const saved = useRef<{ jobId: string; edits: ElementEdits } | null>(null)
  const [correctionsSync, setCorrectionsSync] = useState<CorrectionsSync>('saved')
  const saveSequence = useRef(0) // only the latest save may report its outcome
  const jobId = state.response?.job_id ?? null
  useEffect(() => {
    if (!jobId || !state.response) {
      saved.current = null
      return
    }
    if (saved.current?.jobId !== jobId) {
      saved.current = { jobId, edits: state.response.corrections ?? {} }
      setCorrectionsSync('saved')
    }
    if (sameEdits(saved.current.edits, state.edits)) return
    setCorrectionsSync('saving')
    const edits = state.edits
    const timer = setTimeout(() => {
      const sequence = ++saveSequence.current
      const isLatest = () => sequence === saveSequence.current && saved.current?.jobId === jobId
      saveCorrections(jobId, edits).then(
        () => {
          if (!isLatest()) return
          saved.current = { jobId, edits }
          setCorrectionsSync('saved')
        },
        () => {
          if (isLatest()) setCorrectionsSync('failed')
        },
      )
    }, CORRECTIONS_SAVE_DELAY_MS)
    return () => clearTimeout(timer)
  }, [jobId, state.response, state.edits])

  // Closing the tab inside the save delay: send the latest corrections anyway.
  const latestEdits = useRef(state.edits)
  useEffect(() => {
    latestEdits.current = state.edits
  })
  useEffect(() => {
    const flush = () => {
      const current = saved.current
      if (current && !sameEdits(current.edits, latestEdits.current)) {
        void saveCorrections(current.jobId, latestEdits.current, { keepalive: true }).catch(
          () => undefined,
        )
      }
    }
    window.addEventListener('pagehide', flush)
    return () => window.removeEventListener('pagehide', flush)
  }, [])

  // Warn before a refresh or tab close would throw away a request in progress or corrections the
  // server does not have yet.
  const unsaved = correctionsSync === 'failed'
  useEffect(() => {
    if (state.status !== 'processing' && !unsaved) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [state.status, unsaved])

  // Abort any request if the whole app unmounts.
  useEffect(() => () => inFlight.current?.abort(), [])

  const value = useMemo<OcrSession>(
    () => ({
      ...state,
      correctionsSync,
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
      openDocument,
      deleteDocument,
    }),
    [
      state,
      correctionsSync,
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
      openDocument,
      deleteDocument,
    ],
  )
  return <OcrSessionContext.Provider value={value}>{children}</OcrSessionContext.Provider>
}

const CORRECTIONS_SAVE_DELAY_MS = 700

function sameEdits(a: ElementEdits, b: ElementEdits): boolean {
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every((key) => a[key] === b[key])
}
