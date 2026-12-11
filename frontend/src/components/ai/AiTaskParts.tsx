import { LoaderCircle, MapPin, Sparkles, Trash2 } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { errorText } from '../../i18n/i18n'
import type { ApiError } from '../../services/api'
import type { AiTask } from '../../types/aiTools'
import { taskActive, taskErrorKey, taskProgress } from '../../utils/aiTools'
import { formatDateTime } from '../../utils/format'
import { Alert } from '../common/Alert'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

/** Shows a page (and element) of the document in the preview. Pages are zero-based. */
export type LocateFn = (page: number, element?: number | null) => void

/** "AI-generated · <model>": on every AI result, so it is never mistaken for OCR text. */
export function AiBadge({ model }: { model: string | null }) {
  const { t } = useTranslation()
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 text-[11px] font-semibold text-violet-800 ring-1 ring-violet-200">
      <Sparkles className="size-3" aria-hidden />
      {model ? t('aiTools.generatedBy', { model }) : t('aiTools.generated')}
    </span>
  )
}

/** A small "Page 3" button that shows that place in the document. */
export function PageLink({
  page,
  element,
  onLocate,
}: {
  page: number
  element?: number | null
  onLocate: LocateFn
}) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      onClick={() => onLocate(page, element)}
      aria-label={t('aiTools.showPage', { page: page + 1 })}
      className="text-brand-800 hover:bg-brand-50 focus-visible:outline-brand-500 inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-xs font-semibold underline-offset-2 hover:underline focus-visible:outline-2"
    >
      <MapPin className="size-3" aria-hidden />
      {t('aiTools.pageShort', { page: page + 1 })}
    </button>
  )
}

/** Waiting / working (steps done of total) while a task runs; announced politely. */
export function TaskProgress({ task, label }: { task: AiTask; label: string }) {
  const { t } = useTranslation()
  const { done, total } = taskProgress(task)
  const text =
    task.status === 'queued'
      ? t('aiTools.status.queued')
      : total > 0
        ? t('aiTools.status.runningSteps', { done, total })
        : t('aiTools.status.running')
  return (
    <div className="space-y-1.5">
      <p
        className="flex items-center gap-2 text-xs text-stone-600"
        role="status"
        aria-live="polite"
      >
        <LoaderCircle className="text-brand-600 size-3.5 animate-spin" aria-hidden />
        {text}
      </p>
      {task.status === 'running' && total > 0 && (
        <div
          className="h-1.5 max-w-xs overflow-hidden rounded-full bg-stone-200"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={total}
          aria-valuenow={done}
          aria-valuetext={text}
          aria-label={label}
        >
          <div
            className="from-brand-400 to-brand-500 h-full rounded-full bg-linear-to-r transition-all"
            style={{ width: `${(done / total) * 100}%` }}
          />
        </div>
      )}
    </div>
  )
}

/**
 * One AI task: its name, the AI-generated label with the model, when it ran, progress while it
 * runs, the error if it failed, the result (children) when done, and Delete.
 */
export function TaskCard({
  task,
  title,
  subtitle,
  onDelete,
  deleting,
  children,
}: {
  task: AiTask
  title: string
  subtitle?: string
  onDelete: () => void
  deleting: boolean
  children?: ReactNode
}) {
  const { t, i18n } = useTranslation()
  return (
    <li
      className="space-y-3 rounded-2xl border border-violet-100 bg-violet-50/30 p-4"
      data-testid="ai-task"
      aria-label={title}
    >
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 space-y-1">
          <h3 className="text-sm font-bold text-stone-800">{title}</h3>
          {subtitle && <p className="text-xs break-words text-stone-600">{subtitle}</p>}
          <p className="flex flex-wrap items-center gap-2 text-[11px] text-stone-500">
            <AiBadge model={task.model} />
            <span>{formatDateTime(task.created_at, i18n.language)}</span>
          </p>
        </div>
        <button
          type="button"
          onClick={onDelete}
          disabled={deleting}
          aria-label={t('aiTools.deleteNamed', { name: title })}
          className={`${SECONDARY_BUTTON} px-3 py-1 text-xs hover:border-red-200 hover:text-red-700`}
        >
          <Trash2 className="size-3.5" aria-hidden /> {t('aiTools.delete')}
        </button>
      </div>
      {taskActive(task) && <TaskProgress task={task} label={title} />}
      {task.status === 'failed' && (
        <Alert variant="error" title={t('aiTools.failedTitle')}>
          {t(taskErrorKey(task.error_code))}
        </Alert>
      )}
      {task.status === 'done' && children}
    </li>
  )
}

/** An API error in the current language. */
export function ErrorAlert({ title, error }: { title: string; error: ApiError | null }) {
  const { t, i18n } = useTranslation()
  if (!error) return null
  return (
    <Alert variant="error" title={title}>
      {errorText(t, i18n.language, error)}
    </Alert>
  )
}
