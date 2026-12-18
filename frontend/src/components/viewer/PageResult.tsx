import { CircleMinus, FileQuestion, PencilLine, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import type { OcrPage } from '../../types/ocr'
import { elementKey, isEditable, type ElementEdits } from '../../utils/edits'
import type { PlainWarning } from '../../utils/plainLanguage'
import { useTranslation } from 'react-i18next'
import { translate } from '../../i18n/i18n'
import { ElementBlock } from './ElementBlock'
import { attentionReasons, pageQuality } from '../../utils/pageChecks'
import { isTinyPicture } from '../../utils/pictures'
import { QualityBadge } from './QualityBadge'

interface PageResultProps {
  /**
   * The page's result with the reviewer's corrections applied, or null when the result has nothing
   * for this page (partial result).
   */
  page: OcrPage | null
  /** The same page exactly as the OCR returned it (for "Show original"). */
  originalPage?: OcrPage | null
  /** The reviewer's corrections for the whole result. */
  edits?: ElementEdits
  /** Save a correction (key from utils/edits.ts). Omitted = read-only. */
  onEdit?: (key: string, text: string) => void
  onRevert?: (key: string) => void
  pageIndex: number
  /** Plain-language warnings for this page only. */
  warnings: PlainWarning[]
  selectedIndex?: number | null
  hoveredIndex?: number | null
  onSelect?: (index: number) => void
  onHover?: (index: number | null) => void
  /** Whether picture descriptions were requested for this result. */
  picturesDescribed?: boolean
}

/** One page of the result in the "Document" view, with its quality and warnings. */
export function PageResult({
  page,
  pageIndex,
  warnings,
  selectedIndex = null,
  hoveredIndex = null,
  onSelect,
  onHover,
  picturesDescribed,
  originalPage = null,
  edits = {},
  onEdit,
  onRevert,
}: PageResultProps) {
  const { t } = useTranslation()
  const canEdit = Boolean(onEdit) && Boolean(page?.elements.some(isEditable))
  const reasons = page ? attentionReasons(page) : []
  const listRef = useRef<HTMLDivElement>(null)

  // A box clicked on the preview: scroll its text block into view.
  useEffect(() => {
    if (selectedIndex === null) return
    listRef.current
      ?.querySelector(`[data-element-index="${selectedIndex}"]`)
      ?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [selectedIndex])

  return (
    <section
      className="card overflow-hidden"
      aria-label={t('review.page.resultFor', { page: pageIndex + 1 })}
    >
      <header className="border-line-soft border-l-peach-mid bg-surface flex flex-wrap items-center gap-2 border-b border-l-[3px] px-5 py-3">
        <h3 className="text-ink text-[17px] font-bold tracking-tight">
          {t('common.page', { page: pageIndex + 1 })}
        </h3>
        {page && <QualityBadge quality={pageQuality(page)} />}
        {page && page.quality === 'empty' && (
          <span className="text-body text-xs">{t('quality.empty.hint')}</span>
        )}
        {page && page.quality !== 'empty' && reasons.length > 0 && (
          <span className="text-body text-xs">
            {[
              ...reasons.map((reason) => t(`quality.reasons.${reason}`)),
              t('quality.reasons.compare'),
            ].join(' ')}
          </span>
        )}
      </header>

      {canEdit && (
        <p className="border-line-soft bg-wash-butter text-body flex items-center gap-1.5 border-b px-5 py-2 text-xs">
          <PencilLine className="text-bronze size-3.5 shrink-0" aria-hidden />
          {t('review.page.editHint')}
        </p>
      )}

      {warnings.length > 0 && (
        <ul className="border-butter-mid/40 bg-wash-butter text-butter-ink space-y-1 border-b px-5 py-2.5 text-sm">
          {warnings.map((warning, i) => (
            <li key={i} className="flex gap-2">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              <span>{translate(t, warning.message)}</span>
            </li>
          ))}
        </ul>
      )}

      {!page ? (
        <EmptyPage icon={<FileQuestion className="text-bronze size-7" aria-hidden />}>
          {t('review.page.noData')}
        </EmptyPage>
      ) : page.elements.length === 0 ? (
        <EmptyPage icon={<CircleMinus className="text-bronze size-7" aria-hidden />}>
          {t('review.page.nothingFound')}
        </EmptyPage>
      ) : (
        <div ref={listRef} className="divide-line-soft divide-y">
          {page.elements.map((element, index) => {
            if (isTinyPicture(element)) return null // an icon, not a figure (finding 3.5)
            const key = elementKey(page.page_number, index)
            return (
              // Keyed by page too, so an open editor never carries over to another page's element.
              <div key={key} data-element-index={index}>
                <ElementBlock
                  element={element}
                  selected={index === selectedIndex}
                  highlighted={index === hoveredIndex}
                  onSelect={onSelect ? () => onSelect(index) : undefined}
                  onHover={onHover ? (hovering) => onHover(hovering ? index : null) : undefined}
                  picturesDescribed={picturesDescribed}
                  originalText={
                    key in edits ? (originalPage?.elements[index]?.text ?? '') : undefined
                  }
                  onEdit={onEdit && isEditable(element) ? (text) => onEdit(key, text) : undefined}
                  onRevert={onRevert ? () => onRevert(key) : undefined}
                />
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

function EmptyPage({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
      <span className="bg-pastel-butter text-butter-ink flex size-14 items-center justify-center rounded-full ring-1 ring-white/70">
        {icon}
      </span>
      <p className="text-body max-w-sm text-sm">{children}</p>
    </div>
  )
}
