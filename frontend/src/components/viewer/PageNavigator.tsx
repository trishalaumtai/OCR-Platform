import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { PageQuality } from '../../types/ocr'

/** Status shown as a dot on each page chip. 'missing' = the result has no data for that page. */
export type PageStatus = PageQuality | 'missing'

/** Dot style per status; the spoken label is review.navigator.status.* in the locales. */
const DOTS: Record<PageStatus, string> = {
  ok: 'bg-sage-ink',
  review: 'bg-butter-ink',
  empty: 'bg-muted',
  missing: 'border border-muted bg-surface',
}

/** Above this many pages the chips are replaced by a compact "Page x of N" with arrows only. */
const MAX_CHIPS = 12

/**
 * Page switcher for the review workspace. It drives both the preview and the OCR result, so the
 * two always show the same page.
 */
export function PageNavigator({
  pageIndex,
  pageCount,
  statusOf,
  needsAttention,
  onChange,
}: {
  pageIndex: number
  pageCount: number
  statusOf: (pageIndex: number) => PageStatus
  /** Pages with warnings or a non-ok quality get a stronger outline. */
  needsAttention: Set<number>
  onChange: (pageIndex: number) => void
}) {
  const { t } = useTranslation()
  if (pageCount <= 1) return null
  const arrow =
    'inline-flex size-8 items-center justify-center rounded-full text-body transition hover:bg-pastel-sand hover:text-ink disabled:pointer-events-none disabled:opacity-40'

  return (
    <nav
      aria-label={t('review.navigator.label')}
      className="flex items-center gap-1 rounded-full border border-line bg-surface p-1 shadow-soft-sm"
    >
      <button
        type="button"
        className={arrow}
        onClick={() => onChange(pageIndex - 1)}
        disabled={pageIndex === 0}
        aria-label={t('common.previousPage')}
      >
        <ChevronLeft className="size-4" />
      </button>

      {pageCount <= MAX_CHIPS ? (
        <ol className="flex flex-wrap items-center gap-1">
          {Array.from({ length: pageCount }, (_, index) => {
            const status = statusOf(index)
            const current = index === pageIndex
            const statusLabel = t(`review.navigator.status.${status}`)
            return (
              <li key={index}>
                <button
                  type="button"
                  onClick={() => onChange(index)}
                  aria-current={current ? 'page' : undefined}
                  aria-label={t('review.navigator.chip', { page: index + 1, status: statusLabel })}
                  title={t('review.navigator.chipTitle', { page: index + 1, status: statusLabel })}
                  className={`relative inline-flex h-8 min-w-8 items-center justify-center gap-1 rounded-full px-2.5 text-sm font-semibold tabular-nums transition ${
                    current
                      ? 'bg-pastel-sand font-bold text-sand-ink shadow-soft-sm'
                      : needsAttention.has(index)
                        ? 'text-butter-ink ring-1 ring-butter-ink/40 hover:bg-pastel-butter'
                        : 'text-body hover:bg-cream hover:text-ink'
                  }`}
                >
                  {index + 1}
                  <span className={`size-1.5 rounded-full ${DOTS[status]}`} aria-hidden />
                </button>
              </li>
            )
          })}
        </ol>
      ) : (
        <span className="px-2 text-sm font-bold text-ink tabular-nums" aria-live="polite">
          {t('common.pageOf', { page: pageIndex + 1, count: pageCount })}
        </span>
      )}

      <button
        type="button"
        className={arrow}
        onClick={() => onChange(pageIndex + 1)}
        disabled={pageIndex >= pageCount - 1}
        aria-label={t('common.nextPage')}
      >
        <ChevronRight className="size-4" />
      </button>
    </nav>
  )
}
