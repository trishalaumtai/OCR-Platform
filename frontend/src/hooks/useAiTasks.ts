import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  deleteAiTask,
  getAssistantStatus,
  listAiTasks,
  setAiSuggestionStatus,
  startAiTask,
} from '../services/api'
import type { AssistantStatus } from '../types/assistant'
import type { AiTask, AiTaskRequest, SuggestionStatus } from '../types/aiTools'
import { sortTasks, taskActive } from '../utils/aiTools'

/** How often the list is refreshed while a task is waiting or running. */
const POLL_MS = 2000

const asApiError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err))

/** The assistant's availability (checked once, and on `recheck`). */
export function useAssistantStatus() {
  const [status, setStatus] = useState<AssistantStatus | 'checking' | 'error'>('checking')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    getAssistantStatus(controller.signal)
      .then(setStatus)
      .catch(() => {
        if (!controller.signal.aborted) setStatus('error')
      })
    return () => controller.abort()
  }, [tick])
  const recheck = useCallback(() => {
    setStatus('checking')
    setTick((n) => n + 1)
  }, [])
  const ready = typeof status === 'object' && status.enabled && status.available
  return { status, ready, recheck }
}

/**
 * One document's AI tasks, read from the server (so they survive a reload) and refreshed every
 * couple of seconds while any is queued or running.
 */
export function useAiTasks(jobId: string) {
  const [tasks, setTasks] = useState<AiTask[] | null>(null)
  const [loadError, setLoadError] = useState<ApiError | null>(null)
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((n) => n + 1), [])
  const jobRef = useRef(jobId)
  useEffect(() => {
    jobRef.current = jobId
  })

  useEffect(() => {
    if (!jobId) return
    const controller = new AbortController()
    listAiTasks(jobId, controller.signal)
      .then((list) => {
        setTasks(sortTasks(list))
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setLoadError(asApiError(err))
      })
    return () => controller.abort()
  }, [jobId, tick])

  const active = (tasks ?? []).some(taskActive)
  useEffect(() => {
    if (!active) return
    const timer = setInterval(reload, POLL_MS)
    return () => clearInterval(timer)
  }, [active, reload])

  const replace = useCallback((task: AiTask) => {
    if (task.job_id && task.job_id !== jobRef.current) return
    setTasks((list) => sortTasks([task, ...(list ?? []).filter((t) => t.id !== task.id)]))
  }, [])

  /** Starts a task. Only ever called with a request the user consented to. */
  const start = useCallback(
    async (body: AiTaskRequest) => {
      const task = await startAiTask(jobId, body)
      replace(task)
      return task
    },
    [jobId, replace],
  )

  const remove = useCallback(
    async (taskId: string) => {
      try {
        await deleteAiTask(jobId, taskId)
      } catch (err) {
        // Already gone (expired or deleted elsewhere): just drop it from the list.
        if (!(err instanceof ApiError && err.status === 404)) throw err
      }
      setTasks((list) => list?.filter((t) => t.id !== taskId) ?? null)
    },
    [jobId],
  )

  const decide = useCallback(
    async (taskId: string, suggestionId: string, status: Exclude<SuggestionStatus, 'pending'>) => {
      replace(await setAiSuggestionStatus(jobId, taskId, suggestionId, status))
    },
    [jobId, replace],
  )

  return { tasks, loaded: tasks !== null, loadError, reload, start, remove, decide }
}

export type AiTasksApi = ReturnType<typeof useAiTasks>
export type AssistantStatusApi = ReturnType<typeof useAssistantStatus>
