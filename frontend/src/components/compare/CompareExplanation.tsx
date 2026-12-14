import { RefreshCw, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useAiTasks, useAssistantStatus } from '../../hooks/useAiTasks'
import { useConsentRun } from '../../hooks/useConsentRun'
import { ApiError } from '../../services/api'
import type { AiTaskOf, CompareResult } from '../../types/aiTools'
import { ConsentDialog } from '../ai/ConsentDialog'
import { ErrorAlert, TaskCard } from '../ai/AiTaskParts'
import { Alert } from '../common/Alert'
import { PRIMARY_BUTTON } from '../common/buttonStyles'
import { Panel } from '../common/Panel'

interface CompareExplanationProps {
  first: string
  second: string
  /** Page count of the first document (for the consent dialog). */
  pageCount: number
  /** Nothing to explain when the documents are the same. */
  identical: boolean
}

/**
 * "Explain the differences with AI": optional, after consent (both documents' recognised text and
 * the list of differences are sent). The task runs on the server, on the first document, and is
 * shown like the other AI results: labelled AI-generated, with progress while it runs.
 */
export function CompareExplanation({
  first,
  second,
  pageCount,
  identical,
}: CompareExplanationProps) {
  const { t } = useTranslation()
  const assistant = useAssistantStatus()
  const aiTasks = useAiTasks(first)
  const consent = useConsentRun(aiTasks.start)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const { status, ready, recheck } = assistant
  const tasks = (aiTasks.tasks ?? []).filter(
    (task): task is AiTaskOf<'compare'> => task.tool === 'compare' && task.params?.other === second,
  )
  const running = tasks.some((task) => task.status === 'queued' || task.status === 'running')
  const disabledByServer = typeof status === 'object' && !status.enabled

  async function remove(taskId: string) {
    setBusy(taskId)
    setError(null)
    try {
      await aiTasks.remove(taskId)
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Panel
      title={t('compare.ai.title')}
      actions={<Sparkles className="size-4 text-violet-700" aria-hidden />}
    >
      <div className="space-y-3 p-5" data-testid="compare-ai">
        <p className="text-sm text-stone-600">{t('compare.ai.description')}</p>
        {status !== 'checking' && !ready && (
          <Alert variant="info" title={t('aiTools.unavailable.title')}>
            <p>
              {disabledByServer
                ? t('aiTools.unavailable.disabled')
                : t('aiTools.unavailable.unavailable')}
            </p>
            {!disabledByServer && (
              <button
                type="button"
                onClick={recheck}
                className="mt-1 inline-flex items-center gap-1 font-semibold underline-offset-2 hover:underline"
              >
                <RefreshCw className="size-3.5" aria-hidden /> {t('assistant.retryStatus')}
              </button>
            )}
          </Alert>
        )}
        <button
          type="button"
          onClick={() => consent.ask({ tool: 'compare', params: { other: second } })}
          disabled={!ready || running || identical}
          className={`${PRIMARY_BUTTON} py-2`}
        >
          <Sparkles className="size-4" aria-hidden /> {t('compare.ai.run')}
        </button>
        {identical && <p className="text-xs text-stone-500">{t('compare.ai.nothingToExplain')}</p>}
        <ErrorAlert title={t('aiTools.startFailed')} error={consent.error} />
        <ErrorAlert title={t('aiTools.actionFailed')} error={error} />
        {aiTasks.loadError && !aiTasks.loaded && (
          <ErrorAlert title={t('aiTools.loadFailed')} error={aiTasks.loadError} />
        )}

        {tasks.length > 0 && (
          <ul className="space-y-3" aria-label={t('aiTools.resultsLabel')}>
            {tasks.map((task) => (
              <TaskCard
                key={task.id}
                task={task}
                title={t('aiTools.tools.compare.name')}
                deleting={busy === task.id}
                onDelete={() => {
                  if (!window.confirm(t('aiTools.deleteConfirm'))) return
                  void remove(task.id)
                }}
              >
                {task.result && <ExplanationView result={task.result} />}
              </TaskCard>
            ))}
          </ul>
        )}
      </div>

      <ConsentDialog
        flow={consent.flow}
        status={status}
        pageCount={pageCount}
        sending={consent.sending}
        onAgree={consent.agree}
        onCancel={consent.cancel}
        onConfirm={() => void consent.confirm()}
      />
    </Panel>
  )
}

const IMPORTANCE_STYLE = {
  high: 'bg-red-50 text-red-900 ring-red-200',
  medium: 'bg-amber-50 text-amber-900 ring-amber-200',
  low: 'bg-stone-100 text-stone-700 ring-stone-200',
} as const

/** The model's overview and its list of differences, each with its importance (in words) and pages. */
export function ExplanationView({ result }: { result: CompareResult }) {
  const { t } = useTranslation()
  const pages = (list: number[]) => list.map((p) => p + 1).join(', ')
  return (
    <div className="space-y-3 text-sm" data-testid="compare-explanation">
      <p className="whitespace-pre-wrap text-stone-800">{result.overview}</p>
      {result.differences.length === 0 ? (
        <p className="text-stone-600">{t('compare.ai.noDifferences')}</p>
      ) : (
        <ul className="space-y-2">
          {result.differences.map((difference, i) => {
            const importance =
              difference.importance in IMPORTANCE_STYLE ? difference.importance : 'low'
            return (
              <li key={i} className="rounded-xl border border-stone-200 bg-white p-3">
                <p className="flex flex-wrap items-center gap-2 text-xs text-stone-600">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-bold ring-1 ${IMPORTANCE_STYLE[importance]}`}
                  >
                    {t(`compare.ai.importance.${importance}`)}
                  </span>
                  {difference.first_pages.length > 0 && (
                    <span>
                      {t('compare.ai.firstPages', { pages: pages(difference.first_pages) })}
                    </span>
                  )}
                  {difference.second_pages.length > 0 && (
                    <span>
                      {t('compare.ai.secondPages', { pages: pages(difference.second_pages) })}
                    </span>
                  )}
                </p>
                <p className="mt-1 whitespace-pre-wrap text-stone-900">{difference.text}</p>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
