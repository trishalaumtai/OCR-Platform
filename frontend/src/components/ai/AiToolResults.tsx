import { Check, CheckCircle2, CircleHelp, Copy, Download, X } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { saveFile } from '../../services/api'
import type {
  AiTaskOf,
  Citation,
  FindResult,
  QuestionResult,
  ReviewSuggestion,
  SummaryResult,
  TranslationResult,
} from '../../types/aiTools'
import type { OcrResult } from '../../types/ocr'
import { orderSuggestions, suggestionEdit, translationText } from '../../utils/aiTools'
import { SECONDARY_BUTTON } from '../common/buttonStyles'
import { PageLink, type LocateFn } from './AiTaskParts'
import { copyText } from '../../utils/copyText'

/** AI text is shown as plain text (React escapes it), never as HTML or Markdown. */
const AI_TEXT = 'break-words whitespace-pre-wrap text-sm text-body'

function PageLinks({ pages, onLocate }: { pages: number[]; onLocate: LocateFn }) {
  if (!pages?.length) return null
  return (
    <span className="ml-1 inline-flex flex-wrap gap-0.5 align-middle">
      {pages.map((page) => (
        <PageLink key={page} page={page} onLocate={onLocate} />
      ))}
    </span>
  )
}

export function SummaryView({ result, onLocate }: { result: SummaryResult; onLocate: LocateFn }) {
  const { t } = useTranslation()
  const lists: [string, { text: string; pages: number[] }[]][] = [
    [t('aiTools.summary.keyPoints'), result.key_points ?? []],
    [t('aiTools.summary.actionItems'), result.action_items ?? []],
  ]
  return (
    <div className="space-y-3">
      {result.language && (
        <p className="text-body text-xs" data-testid="summary-language">
          {t('aiTools.summary.writtenIn', {
            language: t(`aiTools.languages.${result.language}`),
          })}
        </p>
      )}
      <p className={AI_TEXT}>{result.overview}</p>
      {lists[0][1].length > 0 && (
        <PointList title={lists[0][0]} items={lists[0][1]} onLocate={onLocate} />
      )}
      {(result.important_dates ?? []).length > 0 && (
        <div>
          <h4 className="text-bronze mb-1 text-[11px] font-bold tracking-[0.14em] uppercase">
            {t('aiTools.summary.dates')}
          </h4>
          <ul className="mt-1 space-y-1">
            {result.important_dates.map((item, i) => (
              <li key={i} className={AI_TEXT}>
                <span className="font-semibold">{item.date}</span> {item.description}
                <PageLinks pages={item.pages} onLocate={onLocate} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {lists[1][1].length > 0 && (
        <PointList title={lists[1][0]} items={lists[1][1]} onLocate={onLocate} />
      )}
    </div>
  )
}

function PointList({
  title,
  items,
  onLocate,
}: {
  title: string
  items: { text: string; pages: number[] }[]
  onLocate: LocateFn
}) {
  return (
    <div>
      <h4 className="text-bronze mb-1 text-[11px] font-bold tracking-[0.14em] uppercase">
        {title}
      </h4>
      <ul className="mt-1 list-disc space-y-1 pl-5">
        {items.map((item, i) => (
          <li key={i} className={AI_TEXT}>
            {item.text}
            <PageLinks pages={item.pages} onLocate={onLocate} />
          </li>
        ))}
      </ul>
    </div>
  )
}

export function TranslationView({
  result,
  documentName,
}: {
  result: TranslationResult
  documentName: string
}) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)
  const text = translationText(result.pages ?? [], (page) =>
    t('aiTools.translation.pageHeading', { page }),
  )
  const base = documentName.replace(/\.[^.]+$/, '') || 'document'

  async function copy() {
    const ok = await copyText(text)
    setCopied(ok)
    if (ok) window.setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="space-y-3">
      <p className="text-body text-xs">
        {t('aiTools.translation.direction', {
          source: t(`aiTools.languages.${result.source_language}`),
          target: t(`aiTools.languages.${result.target}`),
        })}
      </p>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => void copy()}
          className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
        >
          {copied ? (
            <Check className="size-3.5" aria-hidden />
          ) : (
            <Copy className="size-3.5" aria-hidden />
          )}
          {copied ? t('common.copied') : t('aiTools.translation.copy')}
        </button>
        <button
          type="button"
          onClick={() =>
            saveFile({
              filename: `${base}-translation-${result.target}.txt`,
              blob: new Blob([text], { type: 'text/plain;charset=utf-8' }),
            })
          }
          className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
        >
          <Download className="size-3.5" aria-hidden /> {t('aiTools.translation.download')}
        </button>
        <span className="sr-only" aria-live="polite">
          {copied ? t('common.copied') : ''}
        </span>
      </div>
      {(result.pages ?? []).map((page) => (
        <section key={page.page} className="rounded-panel border-line bg-surface border p-3.5">
          <h4 className="text-bronze text-[11px] font-bold tracking-wide uppercase">
            {t('aiTools.translation.pageHeading', { page: page.page + 1 })}
          </h4>
          <p className={`mt-1 ${AI_TEXT}`}>{page.text}</p>
        </section>
      ))}
    </div>
  )
}

function VerifiedBadge({ verified }: { verified: boolean }) {
  const { t } = useTranslation()
  return verified ? (
    <span className="bg-pastel-sage text-sage-ink inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold">
      <CheckCircle2 className="size-3" aria-hidden /> {t('aiTools.verified')}
    </span>
  ) : (
    <span className="bg-pastel-butter text-butter-ink inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold">
      <CircleHelp className="size-3" aria-hidden /> {t('aiTools.unverified')}
    </span>
  )
}

function CitationList({ citations, onLocate }: { citations: Citation[]; onLocate: LocateFn }) {
  const { t } = useTranslation()
  if (!citations.length) return null
  return (
    <div>
      <h4 className="text-bronze mb-1 text-[11px] font-bold tracking-[0.14em] uppercase">
        {t('aiTools.question.sources')}
      </h4>
      <ul className="mt-1 space-y-2">
        {citations.map((citation, i) => (
          <li key={i} className="rounded-panel border-line bg-surface border p-3">
            <p className="flex flex-wrap items-center gap-2">
              <PageLink page={citation.page} onLocate={onLocate} />
              <VerifiedBadge verified={citation.verified} />
            </p>
            <blockquote className="border-pastel-sand text-body mt-1 border-l-2 pl-2.5 text-xs break-words whitespace-pre-wrap">
              {citation.excerpt}
            </blockquote>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function QuestionView({ result, onLocate }: { result: QuestionResult; onLocate: LocateFn }) {
  const { t } = useTranslation()
  return (
    <div className="space-y-3">
      {!result.found && (
        <p className="text-butter-ink text-xs font-bold">{t('aiTools.question.notFound')}</p>
      )}
      <p className={AI_TEXT}>{result.answer}</p>
      <CitationList citations={result.citations ?? []} onLocate={onLocate} />
    </div>
  )
}

export function FindView({ result, onLocate }: { result: FindResult; onLocate: LocateFn }) {
  const { t } = useTranslation()
  if (!result.found || !(result.items ?? []).length) {
    return <p className="text-body text-sm">{t('aiTools.find.nothing')}</p>
  }
  return (
    <div className="rounded-panel border-line bg-surface overflow-x-auto border">
      <table className="w-full min-w-[32rem] text-left text-sm">
        <caption className="sr-only">{t('aiTools.find.caption')}</caption>
        <thead className="bg-cream text-body text-xs font-bold">
          <tr>
            <th scope="col" className="px-3 py-2">
              {t('aiTools.find.label')}
            </th>
            <th scope="col" className="px-3 py-2">
              {t('aiTools.find.value')}
            </th>
            <th scope="col" className="px-3 py-2">
              {t('aiTools.find.page')}
            </th>
            <th scope="col" className="px-3 py-2">
              {t('aiTools.find.excerpt')}
            </th>
          </tr>
        </thead>
        <tbody className="divide-line-soft divide-y align-top">
          {result.items.map((item, i) => (
            <tr key={i}>
              <td className="px-3 py-2 break-words">{item.label}</td>
              <td className="px-3 py-2 font-semibold break-words">{item.value}</td>
              <td className="px-3 py-2">
                <PageLink page={item.page} onLocate={onLocate} />
              </td>
              <td className="text-body px-3 py-2 text-xs break-words">
                <span className="whitespace-pre-wrap">{item.excerpt}</span>
                <span className="mt-1 block">
                  <VerifiedBadge verified={item.verified} />
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/**
 * OCR review: the recognised text beside the AI's suggestion. Accept makes an ordinary correction
 * (so it can be undone like any other); Reject only records the decision. Nothing is applied on
 * its own.
 */
export function ReviewView({
  task,
  reviewed,
  busy,
  onAccept,
  onReject,
  onLocate,
}: {
  task: AiTaskOf<'review'>
  reviewed: OcrResult
  busy: string | null
  onAccept: (suggestion: ReviewSuggestion) => void
  onReject: (suggestion: ReviewSuggestion) => void
  onLocate: LocateFn
}) {
  const { t } = useTranslation()
  const suggestions = orderSuggestions(task.result?.suggestions ?? [])
  if (suggestions.length === 0) {
    return <p className="text-body text-sm">{t('aiTools.review.none')}</p>
  }
  const pending = suggestions.filter((s) => s.status === 'pending').length
  return (
    <div className="space-y-2">
      <p className="text-body text-xs">
        {t('aiTools.review.count', { count: suggestions.length, pending })}{' '}
        {t('aiTools.review.howUndo')}
      </p>
      <ul className="space-y-2">
        {suggestions.map((suggestion) => {
          const stillApplies = suggestionEdit(reviewed, suggestion) !== null
          const key = `${task.id}:${suggestion.id}`
          return (
            <li
              key={suggestion.id}
              className="rounded-panel border-line bg-surface border p-3.5"
              data-testid="review-suggestion"
            >
              <p className="text-body flex flex-wrap items-center gap-2 text-xs">
                <PageLink page={suggestion.page} element={suggestion.element} onLocate={onLocate} />
                <span>
                  {t(`aiTools.review.reasons.${suggestion.reason}`, {
                    defaultValue: t('aiTools.review.reasons.other'),
                  })}
                </span>
                {suggestion.status !== 'pending' && (
                  <span
                    className={`rounded-full px-2 py-0.5 font-semibold ${
                      suggestion.status === 'accepted'
                        ? 'bg-pastel-sage text-sage-ink'
                        : 'bg-line-soft text-body'
                    }`}
                  >
                    {t(`aiTools.suggestion.${suggestion.status}`)}
                  </span>
                )}
              </p>
              <dl className="mt-2 grid gap-2 sm:grid-cols-2">
                <div className="bg-cream min-w-0 rounded-[14px] p-2.5">
                  <dt className="text-body text-[11px] font-bold">
                    {t('aiTools.review.original')}
                  </dt>
                  <dd className="text-ink text-sm break-words whitespace-pre-wrap">
                    {suggestion.original}
                  </dd>
                </div>
                <div className="bg-wash-lilac min-w-0 rounded-[14px] p-2.5">
                  <dt className="text-lilac-ink text-[11px] font-bold tracking-wide uppercase">
                    {t('aiTools.review.suggested')}
                  </dt>
                  <dd className="text-ink text-sm break-words whitespace-pre-wrap">
                    {suggestion.suggestion}
                  </dd>
                </div>
              </dl>
              {suggestion.status === 'pending' && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onAccept(suggestion)}
                    disabled={!stillApplies || busy !== null}
                    aria-busy={busy === key}
                    className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
                  >
                    <Check className="size-3.5" aria-hidden /> {t('aiTools.suggestion.accept')}
                  </button>
                  <button
                    type="button"
                    onClick={() => onReject(suggestion)}
                    disabled={busy !== null}
                    className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
                  >
                    <X className="size-3.5" aria-hidden /> {t('aiTools.suggestion.reject')}
                  </button>
                  {!stillApplies && (
                    <span className="text-butter-ink text-xs font-bold">
                      {t('aiTools.review.stale')}
                    </span>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
