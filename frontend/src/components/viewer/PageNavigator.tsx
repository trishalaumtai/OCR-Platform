import { ChevronLeft, ChevronRight } from 'lucide-react'
import type { PageQuality } from '../../types/ocr'

/** Status shown as a dot on each page chip. 'missing' = the result has no data for that page. */
export type PageStatus = PageQuality | 'missing'

const DOTS: Record<PageStatus, { className: string; label: string }> = {
  ok: { className: 'bg-emerald-500', label: 'looks good' },
  review: { className: 'bg-orange-500', label: 'please check' },
  empty: { className: 'bg-stone-400', label: 'no text found' },
  missing: { className: 'border border-stone-400 bg-white', label: 'no result' },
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
  if (pageCount <= 1) return null
  const arrow =
    'inline-flex size-8 items-center justify-center rounded-full text-stone-600 transition hover:bg-brand-50 hover:text-stone-800 disabled:pointer-events-none disabled:opacity-40'

  return (
    <nav
      aria-label="Result pages"
      className="flex items-center gap-1 rounded-full border border-stone-200/70 bg-white p-1 shadow-xs"
    >
      <button
        type="button"
        className={arrow}
        onClick={() => onChange(pageIndex - 1)}
        disabled={pageIndex === 0}
        aria-label="Previous page"
      >
        <ChevronLeft className="size-4" />
      </button>

      {pageCount <= MAX_CHIPS ? (
        <ol className="flex flex-wrap items-center gap-1">
          {Array.from({ length: pageCount }, (_, index) => {
            const status = statusOf(index)
            const current = index === pageIndex
            const dot = DOTS[status]
            return (
              <li key={index}>
                <button
                  type="button"
                  onClick={() => onChange(index)}
                  aria-current={current ? 'page' : undefined}
                  aria-label={`Page ${index + 1}, ${dot.label}`}
                  title={`Page ${index + 1}: ${dot.label}`}
                  className={`relative inline-flex h-8 min-w-8 items-center justify-center gap-1 rounded-full px-2.5 text-sm font-semibold tabular-nums transition ${
                    current
                      ? 'from-brand-300 to-brand-500 text-brand-950 bg-linear-to-r shadow-sm'
                      : needsAttention.has(index)
                        ? 'text-stone-700 ring-1 ring-orange-300 hover:bg-orange-50'
                        : 'hover:bg-brand-50 text-stone-600'
                  }`}
                >
                  {index + 1}
                  <span className={`size-1.5 rounded-full ${dot.className}`} aria-hidden />
                </button>
              </li>
            )
          })}
        </ol>
      ) : (
        <span className="px-2 text-sm font-semibold text-stone-700 tabular-nums" aria-live="polite">
          Page {pageIndex + 1} of {pageCount}
        </span>
      )}

      <button
        type="button"
        className={arrow}
        onClick={() => onChange(pageIndex + 1)}
        disabled={pageIndex >= pageCount - 1}
        aria-label="Next page"
      >
        <ChevronRight className="size-4" />
      </button>
    </nav>
  )
}
