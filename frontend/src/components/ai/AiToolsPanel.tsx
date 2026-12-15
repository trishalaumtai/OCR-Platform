import { RefreshCw, Sparkles } from 'lucide-react'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { AiTasksApi, AssistantStatusApi } from '../../hooks/useAiTasks'
import { currentLanguage } from '../../i18n/i18n'
import { ApiError } from '../../services/api'
import type { AiTask, AiToolName, ReviewSuggestion } from '../../types/aiTools'
import type { OcrResult } from '../../types/ocr'
import { suggestionEdit, type AiRunDraft } from '../../utils/aiTools'
import { Alert } from '../common/Alert'
import { PRIMARY_BUTTON } from '../common/buttonStyles'
import { Panel } from '../common/Panel'
import { ErrorAlert, TaskCard, type LocateFn } from './AiTaskParts'
import { FindView, QuestionView, ReviewView, SummaryView, TranslationView } from './AiToolResults'
import { useConsentRun } from '../../hooks/useConsentRun'
import { ConsentDialog } from './ConsentDialog'

/** The tools offered here; "fields" lives in the Key information view. */
const TOOLS = ['summary', 'translation', 'question', 'find', 'review'] as const

/** One pastel per tool, so the tool picker is a visible colour row rather than uniform pills. */
const TOOL_TONES = [
  'border-peach-mid/70 bg-pastel-peach text-peach-ink',
  'border-sky-mid/70 bg-pastel-sky text-sky-ink',
  'border-sage-mid/70 bg-pastel-sage text-sage-ink',
  'border-butter-mid/80 bg-pastel-butter text-butter-ink',
  'border-lilac-mid/70 bg-pastel-lilac text-lilac-ink',
]
type PanelTool = (typeof TOOLS)[number]

const MAX_QUESTION = 1000
const MAX_FIND = 500

interface AiToolsPanelProps {
  documentName: string
  /** The result with the user's corrections (suggestions are checked and applied against it). */
  reviewed: OcrResult
  pageCount: number
  currentPage: number
  assistant: AssistantStatusApi
  aiTasks: AiTasksApi
  /** The existing correction mechanism: an accepted suggestion becomes an ordinary correction. */
  editElement: (key: string, text: string) => void
  onLocate: LocateFn
}

/**
 * "AI document tools": Summarise, Translate, Ask this document, Find information and Review OCR
 * errors. Separate from the chat assistant and from the OCR text: every result is labelled as
 * AI-generated with its model, and nothing in the document changes unless the user accepts a
 * suggestion. Every run asks for consent first.
 */
export function AiToolsPanel({
  documentName,
  reviewed,
  pageCount,
  currentPage,
  assistant,
  aiTasks,
  editElement,
  onLocate,
}: AiToolsPanelProps) {
  const { t } = useTranslation()
  const groupId = useId()
  const [tool, setTool] = useState<PanelTool>('summary')
  const [length, setLength] = useState<'short' | 'detailed'>('short')
  const [target, setTarget] = useState<'en' | 'ms'>(() =>
    currentLanguage() === 'ms' ? 'en' : 'ms',
  )
  const [question, setQuestion] = useState('')
  const [request, setRequest] = useState('')
  const [reviewScope, setReviewScope] = useState<'page' | 'document'>('page')
  const [busy, setBusy] = useState<string | null>(null)
  const [actionError, setActionError] = useState<ApiError | null>(null)
  const consent = useConsentRun(aiTasks.start)
  const { status, ready, recheck } = assistant

  const draft = ((): AiRunDraft | null => {
    switch (tool) {
      case 'summary':
        return { tool, params: { length } }
      case 'translation':
        return { tool, params: { target, source: 'auto' } }
      case 'question': {
        const q = question.trim()
        return q && q.length <= MAX_QUESTION ? { tool, params: { question: q } } : null
      }
      case 'find': {
        const r = request.trim()
        return r && r.length <= MAX_FIND ? { tool, params: { request: r } } : null
      }
      case 'review':
        return { tool, params: { pages: reviewScope === 'page' ? [currentPage] : null } }
    }
  })()

  async function act(key: string, action: () => Promise<unknown>) {
    setBusy(key)
    setActionError(null)
    try {
      await action()
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setBusy(null)
    }
  }

  function accept(task: AiTask, suggestion: ReviewSuggestion) {
    // Worked out on the text as it is now; applied as an ordinary (undoable) correction.
    const edit = suggestionEdit(reviewed, suggestion)
    if (!edit) return
    void act(`${task.id}:${suggestion.id}`, async () => {
      editElement(edit.key, edit.text)
      await aiTasks.decide(task.id, suggestion.id, 'accepted')
    })
  }

  // "fields" lives in the Key information view and "compare" on the Compare page.
  const tasks = (aiTasks.tasks ?? []).filter(
    (task) => task.tool !== 'fields' && task.tool !== 'compare',
  )
  const unavailable = status !== 'checking' && !ready
  const disabledText =
    typeof status === 'object' && !status.enabled
      ? t('aiTools.unavailable.disabled')
      : t('aiTools.unavailable.unavailable')

  return (
    <Panel
      title={t('aiTools.title')}
      actions={<Sparkles className="size-4 text-lilac-ink" aria-hidden />}
    >
      <div className="space-y-4 p-5" data-testid="ai-tools">
        <p className="text-sm text-body">{t('aiTools.intro')}</p>

        {unavailable && (
          <Alert variant="info" title={t('aiTools.unavailable.title')}>
            <p>{disabledText}</p>
            {!(typeof status === 'object' && !status.enabled) && (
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

        <fieldset disabled={!ready} className="min-w-0 space-y-3 disabled:opacity-60">
          <legend className="sr-only">{t('aiTools.chooseTool')}</legend>
          <div className="flex flex-wrap gap-1.5">
            {TOOLS.map((id, index) => (
              <label
                key={id}
                className={`has-[:focus-visible]:ring-bronze/40 cursor-pointer rounded-full border px-3.5 py-1.5 text-sm font-bold transition has-[:focus-visible]:ring-2 ${
                  tool === id
                    ? `${TOOL_TONES[index]} shadow-soft-sm`
                    : 'border-line bg-surface text-body hover:bg-cream'
                }`}
              >
                <input
                  type="radio"
                  name={`${groupId}-tool`}
                  value={id}
                  checked={tool === id}
                  onChange={() => setTool(id)}
                  className="sr-only"
                />
                {t(`aiTools.tools.${id}.name`)}
              </label>
            ))}
          </div>
          <p className="text-xs text-body">{t(`aiTools.tools.${tool}.description`)}</p>

          <ToolOptions
            tool={tool}
            groupId={groupId}
            length={length}
            setLength={setLength}
            target={target}
            setTarget={setTarget}
            question={question}
            setQuestion={setQuestion}
            request={request}
            setRequest={setRequest}
            reviewScope={reviewScope}
            setReviewScope={setReviewScope}
            currentPage={currentPage}
          />

          <button
            type="button"
            onClick={() => draft && consent.ask(draft)}
            disabled={!ready || !draft}
            className={`${PRIMARY_BUTTON} py-2`}
          >
            <Sparkles className="size-4" aria-hidden /> {t(`aiTools.tools.${tool}.run`)}
          </button>
        </fieldset>

        <ErrorAlert title={t('aiTools.startFailed')} error={consent.error} />
        <ErrorAlert title={t('aiTools.actionFailed')} error={actionError} />
        {aiTasks.loadError && !aiTasks.loaded && (
          <ErrorAlert title={t('aiTools.loadFailed')} error={aiTasks.loadError} />
        )}

        {tasks.length > 0 && (
          <ul className="space-y-3" aria-label={t('aiTools.resultsLabel')}>
            {tasks.map((task) => (
              <TaskCard
                key={task.id}
                task={task}
                title={t(`aiTools.tools.${task.tool}.name`)}
                subtitle={taskSubtitle(t, task)}
                deleting={busy === `delete:${task.id}`}
                onDelete={() => {
                  if (!window.confirm(t('aiTools.deleteConfirm'))) return
                  void act(`delete:${task.id}`, () => aiTasks.remove(task.id))
                }}
              >
                <TaskResult
                  task={task}
                  documentName={documentName}
                  reviewed={reviewed}
                  busy={busy}
                  onAccept={(s) => accept(task, s)}
                  onReject={(s) =>
                    void act(`${task.id}:${s.id}`, () => aiTasks.decide(task.id, s.id, 'rejected'))
                  }
                  onLocate={onLocate}
                />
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

function taskSubtitle(t: ReturnType<typeof useTranslation>['t'], task: AiTask): string | undefined {
  switch (task.tool) {
    case 'question':
      return task.params?.question
    case 'find':
      return task.params?.request
    case 'summary':
      return t(`aiTools.summary.${task.params?.length === 'detailed' ? 'detailed' : 'short'}`)
    case 'translation':
      return t('aiTools.translation.into', {
        target: t(`aiTools.languages.${task.params?.target}`),
      })
    case 'review':
      return task.params?.pages?.length
        ? t('aiTools.review.pages', {
            count: task.params.pages.length,
            pages: task.params.pages.map((p) => p + 1).join(', '),
          })
        : t('aiTools.review.wholeDocument')
    default:
      return undefined
  }
}

function TaskResult({
  task,
  documentName,
  reviewed,
  busy,
  onAccept,
  onReject,
  onLocate,
}: {
  task: AiTask
  documentName: string
  reviewed: OcrResult
  busy: string | null
  onAccept: (s: ReviewSuggestion) => void
  onReject: (s: ReviewSuggestion) => void
  onLocate: LocateFn
}) {
  if (!task.result) return null
  switch (task.tool) {
    case 'summary':
      return task.result && <SummaryView result={task.result} onLocate={onLocate} />
    case 'translation':
      return task.result && <TranslationView result={task.result} documentName={documentName} />
    case 'question':
      return task.result && <QuestionView result={task.result} onLocate={onLocate} />
    case 'find':
      return task.result && <FindView result={task.result} onLocate={onLocate} />
    case 'review':
      return (
        <ReviewView
          task={task}
          reviewed={reviewed}
          busy={busy}
          onAccept={onAccept}
          onReject={onReject}
          onLocate={onLocate}
        />
      )
    default:
      return null
  }
}

const INPUT =
  'block w-full rounded-input border border-line bg-paper px-3.5 py-2.5 text-sm text-ink outline-none placeholder:text-muted focus:border-bronze focus:bg-surface focus:ring-2 focus:ring-bronze/20 disabled:bg-cream disabled:text-muted'

function ToolOptions(props: {
  tool: AiToolName
  groupId: string
  length: 'short' | 'detailed'
  setLength: (v: 'short' | 'detailed') => void
  target: 'en' | 'ms'
  setTarget: (v: 'en' | 'ms') => void
  question: string
  setQuestion: (v: string) => void
  request: string
  setRequest: (v: string) => void
  reviewScope: 'page' | 'document'
  setReviewScope: (v: 'page' | 'document') => void
  currentPage: number
}) {
  const { t } = useTranslation()
  const id = props.groupId
  switch (props.tool) {
    case 'summary':
      return (
        <RadioRow
          legend={t('aiTools.summary.lengthLabel')}
          name={`${id}-length`}
          value={props.length}
          options={[
            ['short', t('aiTools.summary.short')],
            ['detailed', t('aiTools.summary.detailed')],
          ]}
          onChange={props.setLength}
        />
      )
    case 'translation':
      return (
        <div className="space-y-1">
          <label htmlFor={`${id}-target`} className="text-xs font-bold text-body">
            {t('aiTools.translation.targetLabel')}
          </label>
          <select
            id={`${id}-target`}
            value={props.target}
            onChange={(e) => props.setTarget(e.target.value as 'en' | 'ms')}
            className="block rounded-full border border-line bg-surface px-3.5 py-2 text-sm font-medium text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze"
          >
            <option value="en">{t('aiTools.languages.en')}</option>
            <option value="ms">{t('aiTools.languages.ms')}</option>
          </select>
          <p className="text-xs text-body">{t('aiTools.translation.sourceAuto')}</p>
        </div>
      )
    case 'question':
      return (
        <TextInput
          id={`${id}-question`}
          label={t('aiTools.question.label')}
          value={props.question}
          onChange={props.setQuestion}
          max={MAX_QUESTION}
          multiline
        />
      )
    case 'find':
      return (
        <TextInput
          id={`${id}-find`}
          label={t('aiTools.find.requestLabel')}
          hint={t('aiTools.find.requestHint')}
          value={props.request}
          onChange={props.setRequest}
          max={MAX_FIND}
        />
      )
    case 'review':
      return (
        <RadioRow
          legend={t('aiTools.review.scopeLabel')}
          name={`${id}-scope`}
          value={props.reviewScope}
          options={[
            ['page', t('aiTools.review.thisPage', { page: props.currentPage + 1 })],
            ['document', t('aiTools.review.wholeDocument')],
          ]}
          onChange={props.setReviewScope}
        />
      )
    default:
      return null
  }
}

function RadioRow<T extends string>({
  legend,
  name,
  value,
  options,
  onChange,
}: {
  legend: string
  name: string
  value: T
  options: [T, string][]
  onChange: (value: T) => void
}) {
  return (
    <fieldset className="min-w-0">
      <legend className="text-xs font-bold text-body">{legend}</legend>
      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
        {options.map(([option, label]) => (
          <label key={option} className="flex items-center gap-1.5 text-sm text-body">
            <input
              type="radio"
              name={name}
              value={option}
              checked={value === option}
              onChange={() => onChange(option)}
              className="accent-bronze"
            />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

function TextInput({
  id,
  label,
  hint,
  value,
  onChange,
  max,
  multiline = false,
}: {
  id: string
  label: string
  hint?: string
  value: string
  onChange: (value: string) => void
  max: number
  multiline?: boolean
}) {
  const { t } = useTranslation()
  const tooLong = value.trim().length > max
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="text-xs font-bold text-body">
        {label}
      </label>
      {multiline ? (
        <textarea
          id={id}
          value={value}
          rows={3}
          onChange={(e) => onChange(e.target.value)}
          aria-invalid={tooLong}
          aria-describedby={`${id}-count`}
          className={`${INPUT} resize-y`}
        />
      ) : (
        <input
          id={id}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-invalid={tooLong}
          aria-describedby={`${id}-count`}
          className={INPUT}
        />
      )}
      <p id={`${id}-count`} className={`text-xs ${tooLong ? 'text-rose-ink' : 'text-body'}`}>
        {hint ? `${hint} ` : ''}
        {t('aiTools.charCount', { count: value.trim().length, max })}
      </p>
    </div>
  )
}
