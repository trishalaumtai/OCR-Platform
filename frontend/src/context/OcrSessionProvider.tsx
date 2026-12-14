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
import type { OcrCapabilities, ReviewedFields } from '../types/ocr'
import type { ElementEdits } from '../utils/edits'
import { useAuth } from './authContext'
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
  const { refreshUsage } = useAuth()
  // Idempotency-Key of the current submission. Kept only when the last attempt may have reached the
  // server without an answer (timeout, network), so "Try again" cannot start the same job twice.
  const submissionKey = useRef<string | null>(null)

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
      submissionKey.current = null
      dispatch({ type: 'select', file })
    },
    [cancel],
  )

  const removeFile = useCallback(() => {
    cancel()
    submissionKey.current = null
    dispatch({ type: 'remove' })
  }, [cancel])

  const updateSettings = useCallback((patch: Partial<ProcessingSettings>) => {
    submissionKey.current = null // different settings: a different submission
    dispatch({ type: 'settings', patch })
  }, [])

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

  const process = useCallback(
    async (
      capabilities: OcrCapabilities,
      { pdfPassword }: { pdfPassword?: string } = {},
    ): Promise<ProcessOutcome> => {
      const file = latestFile.current
      // A request is already running: ignore the duplicate instead of sending it twice.
      if (!file || inFlight.current) return 'ignored'

      const settings = latestSettings.current
      const goalId = settings.goal ?? capabilities.default_goal
      const goal = capabilities.goals.find((g) => g.id === goalId)
      if (!goal) return 'ignored'

      const controller = new AbortController()
      inFlight.current = controller
      submissionKey.current ??= newSubmissionKey()
      dispatch({ type: 'start' })
      try {
        const hasExpertValues = Object.values(settings.expert).some((v) => v !== undefined)
        const response = await processDocument(
          file,
          {
            goal: goal.id,
            fields: settings.fields,
            pictures: goal.picture_options ? settings.pictures : undefined,
            pdfPassword,
            expert: capabilities.expert_mode && hasExpertValues ? settings.expert : undefined,
          },
          {
            signal: controller.signal,
            idempotencyKey: submissionKey.current,
            timeoutMs: processTimeoutMs(capabilities.processing_timeout_seconds),
            onJobStatus: (jobStatus) => {
              if (inFlight.current === controller)
                dispatch({ type: 'jobProgress', status: jobStatus })
            },
          },
        )
        // Cancelled (or the file replaced) while waiting: drop the late answer.
        if (inFlight.current !== controller) return 'cancelled'
        submissionKey.current = null
        dispatch({ type: 'succeed', response, goal })
        return 'completed'
      } catch (error) {
        if (inFlight.current !== controller) return 'cancelled'
        const failure = toProcessingError(error)
        if (failure.code !== 'timeout' && failure.code !== 'network_error')
          submissionKey.current = null
        dispatch({ type: 'fail', error: failure })
        return 'failed'
      } finally {
        if (inFlight.current === controller) inFlight.current = null
        refreshUsage() // pages used and active jobs changed (or the refusal explains why not)
      }
    },
    [refreshUsage],
  )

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

  const setFields = useCallback(
    (forJob: string, fields: ReviewedFields) => dispatch({ type: 'fields', jobId: forJob, fields }),
    [],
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
  const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const jobId = state.response?.job_id ?? null

  /** PUTs `edits` now. Resolves once the server has them; rejects (and reports 'failed') if not. */
  const saveNow = useCallback(async (forJob: string, edits: ElementEdits) => {
    const sequence = ++saveSequence.current
    const isLatest = () => sequence === saveSequence.current && saved.current?.jobId === forJob
    try {
      await saveCorrections(forJob, edits)
    } catch (error) {
      if (isLatest()) setCorrectionsSync('failed')
      throw error
    }
    if (isLatest()) {
      saved.current = { jobId: forJob, edits }
      setCorrectionsSync('saved')
    }
  }, [])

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
      saveTimer.current = undefined
      saveNow(jobId, edits).catch(() => undefined)
    }, CORRECTIONS_SAVE_DELAY_MS)
    saveTimer.current = timer
    return () => {
      clearTimeout(timer)
      if (saveTimer.current === timer) saveTimer.current = undefined
    }
  }, [jobId, state.response, state.edits, saveNow])

  // Closing the tab inside the save delay: send the latest corrections anyway.
  const latestEdits = useRef(state.edits)
  useEffect(() => {
    latestEdits.current = state.edits
  })

  // Exports are made on the server from the saved corrections: save any pending ones right away
  // (skipping the delay), and wait for that save. Rejects if the server could not save them.
  const flushCorrections = useCallback(async () => {
    const current = saved.current
    const edits = latestEdits.current
    if (!current) return
    clearTimeout(saveTimer.current)
    saveTimer.current = undefined
    // Also re-sends while an earlier save of the same edits is still on its way: a PUT replaces
    // the whole set, so sending it twice is harmless, and this one is known to have finished.
    if (sameEdits(current.edits, edits)) return
    await saveNow(current.jobId, edits)
  }, [saveNow])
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
      flushCorrections,
      setFields,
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
      flushCorrections,
      setFields,
    ],
  )
  return <OcrSessionContext.Provider value={value}>{children}</OcrSessionContext.Provider>
}

const CORRECTIONS_SAVE_DELAY_MS = 700

function sameEdits(a: ElementEdits, b: ElementEdits): boolean {
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every((key) => a[key] === b[key])
}

function newSubmissionKey(): string {
  return typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
        b.toString(16).padStart(2, '0'),
      ).join('')
}
