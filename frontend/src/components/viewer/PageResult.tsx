import { CircleMinus, FileQuestion, PencilLine, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import type { OcrPage } from '../../types/ocr'
import { elementKey, isEditable, type ElementEdits } from '../../utils/edits'
import type { PlainWarning } from '../../utils/plainLanguage'
import { useTranslation } from 'react-i18next'
import { translate } from '../../i18n/i18n'
import { ElementBlock } from './ElementBlock'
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
  showDetails: boolean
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
  showDetails,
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
      <header className="flex flex-wrap items-center gap-2 border-b border-line-soft bg-linear-to-r from-pastel-peach/30 via-pastel-sky/25 to-transparent px-5 py-3">
        <h3 className="text-[17px] font-bold tracking-tight text-ink">
          {t('common.page', { page: pageIndex + 1 })}
        </h3>
        {page && <QualityBadge quality={page.quality} />}
        {page && page.quality !== 'ok' && (
          <span className="text-xs text-body">{t(`quality.${page.quality}.hint`)}</span>
        )}
        {showDetails && page && (
          <span className="ml-auto font-mono text-[11px] text-body">
            quality:{page.quality} · text_layer:{String(page.text_layer_available)} · elements:
            {page.elements.length}
            {page.trimmed && ` · trimmed:${page.trimmed.rule}/${page.trimmed.mode}`}
          </span>
        )}
      </header>

      {canEdit && (
        <p className="flex items-center gap-1.5 border-b border-line-soft bg-linear-to-r from-pastel-butter/50 via-pastel-peach/25 to-transparent px-5 py-2 text-xs text-body">
          <PencilLine className="size-3.5 shrink-0 text-bronze" aria-hidden />
          {t('review.page.editHint')}
        </p>
      )}

      {warnings.length > 0 && (
        <ul className="space-y-1 border-b border-butter-mid/70 bg-pastel-butter/60 px-5 py-2.5 text-sm text-butter-ink">
          {warnings.map((warning, i) => (
            <li key={i} className="flex gap-2">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              <span>
                {translate(t, warning.message)}
                {showDetails && (
                  <span className="block font-mono text-[11px] opacity-70">{warning.original}</span>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}

      {!page ? (
        <EmptyPage icon={<FileQuestion className="size-7 text-bronze" aria-hidden />}>
          {t('review.page.noData')}
        </EmptyPage>
      ) : page.elements.length === 0 ? (
        <EmptyPage icon={<CircleMinus className="size-7 text-bronze" aria-hidden />}>
          {t('review.page.nothingFound')}
        </EmptyPage>
      ) : (
        <div ref={listRef} className="divide-y divide-line-soft">
          {page.elements.map((element, index) => {
            const key = elementKey(page.page_number, index)
            return (
              // Keyed by page too, so an open editor never carries over to another page's element.
              <div key={key} data-element-index={index}>
                <ElementBlock
                  element={element}
                  showDetails={showDetails}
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
      <span className="flex size-14 items-center justify-center rounded-full bg-linear-to-br from-pastel-sand via-pastel-peach to-pastel-rose text-bronze ring-1 ring-white/80">{icon}</span>
      <p className="max-w-sm text-sm text-body">{children}</p>
    </div>
  )
}
