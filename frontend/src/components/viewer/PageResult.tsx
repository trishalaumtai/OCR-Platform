import { CircleMinus, FileQuestion, PencilLine, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import type { OcrPage } from '../../types/ocr'
import { elementKey, isEditable, type ElementEdits } from '../../utils/edits'
import type { PlainWarning } from '../../utils/plainLanguage'
import { QUALITY_LABELS } from '../../utils/plainLanguage'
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
    <section className="card overflow-hidden" aria-label={`Result for page ${pageIndex + 1}`}>
      <header className="flex flex-wrap items-center gap-2 border-b border-stone-100 px-5 py-3">
        <h3 className="text-[15px] font-bold">Page {pageIndex + 1}</h3>
        {page && <QualityBadge quality={page.quality} />}
        {page && page.quality !== 'ok' && (
          <span className="text-xs text-stone-500">{QUALITY_LABELS[page.quality].hint}</span>
        )}
        {showDetails && page && (
          <span className="ml-auto font-mono text-[11px] text-stone-400">
            quality:{page.quality} · text_layer:{String(page.text_layer_available)} · elements:
            {page.elements.length}
            {page.trimmed && ` · trimmed:${page.trimmed.rule}/${page.trimmed.mode}`}
          </span>
        )}
      </header>

      {canEdit && (
        <p className="flex items-center gap-1.5 border-b border-stone-100 bg-stone-50/60 px-5 py-2 text-xs text-stone-600">
          <PencilLine className="size-3.5 shrink-0 text-stone-400" aria-hidden />
          Spotted a mistake? Use the pencil beside any block to correct it. Corrections are used in
          the Text and Tables views and in exports.
        </p>
      )}

      {warnings.length > 0 && (
        <ul className="space-y-1 border-b border-orange-100 bg-orange-50/60 px-5 py-2.5 text-sm text-orange-900">
          {warnings.map((warning, i) => (
            <li key={i} className="flex gap-2">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              <span>
                {warning.message}
                {showDetails && (
                  <span className="block font-mono text-[11px] opacity-70">{warning.original}</span>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}

      {!page ? (
        <EmptyPage icon={<FileQuestion className="size-7 text-stone-300" aria-hidden />}>
          The result has no data for this page. The OCR service may have returned only part of the
          document.
        </EmptyPage>
      ) : page.elements.length === 0 ? (
        <EmptyPage icon={<CircleMinus className="size-7 text-stone-300" aria-hidden />}>
          Nothing was found on this page. If the page has text, it may be blank, very faint, or a
          photo; compare it with the original on the left.
        </EmptyPage>
      ) : (
        <div ref={listRef} className="divide-y divide-stone-100">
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
      {icon}
      <p className="max-w-sm text-sm text-stone-500">{children}</p>
    </div>
  )
}
