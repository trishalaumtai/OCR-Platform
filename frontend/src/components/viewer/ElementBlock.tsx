import { CircleAlert, ImageIcon, PencilLine, Scissors, Undo2 } from 'lucide-react'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { OcrElement } from '../../types/ocr'
import { usableBBox } from '../../utils/bbox'
import { formulaToReadable } from '../../utils/formula'
import { parseLatexTableGrid } from '../../utils/latexTable'
import { mediaUrl } from '../../utils/media'
import { DataTable } from './DataTable'
import { ElementEditor } from './ElementEditor'
import { ELEMENT_STYLES, elementLabelKey } from './elementStyles'

/** Below this confidence (only the backup engine reports one) the block asks the reader to check it. */
const LOW_CONFIDENCE = 0.7

interface ElementBlockProps {
  element: OcrElement
  showDetails: boolean
  selected?: boolean
  highlighted?: boolean
  /** Select this element (highlights its box on the preview). Omitted = not selectable. */
  onSelect?: () => void
  onHover?: (hovering: boolean) => void
  /** Whether picture descriptions were requested (from the response's options). */
  picturesDescribed?: boolean
  /** The OCR's original text when the reviewer has corrected this element; undefined otherwise. */
  originalText?: string
  /** Save a correction. Omitted = this element cannot be edited. */
  onEdit?: (text: string) => void
  /** Undo this element's correction. */
  onRevert?: () => void
}

/**
 * One recognised element, shown the way a reader expects: headings as headings, paragraphs as
 * text, tables as tables, formulas in readable form, images as a described placeholder.
 * Technical metadata appears only with "Technical details" on.
 *
 * Only the labels around the content are translated. The element's own text is OCR output and is
 * always shown exactly as returned (or as the reviewer corrected it), never translated.
 */
export function ElementBlock({
  element,
  showDetails,
  selected = false,
  highlighted = false,
  onSelect,
  onHover,
  picturesDescribed = true,
  originalText,
  onEdit,
  onRevert,
}: ElementBlockProps) {
  const { t } = useTranslation()
  const style = ELEMENT_STYLES[element.type] ?? ELEMENT_STYLES.Text
  const typeLabel = t(elementLabelKey(element.type)).toLocaleLowerCase()
  const [editing, setEditing] = useState(false)
  const hintId = useId()
  const canLocate = Boolean(onSelect) && usableBBox(element.bbox) !== null && !editing
  const edited = originalText !== undefined
  // Hidden until hover on a mouse; always visible on touch screens, which cannot hover.
  const hoverReveal =
    'opacity-0 group-hover:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100'

  return (
    // The block itself selects the element (click, or Tab then Enter/Space), which highlights its
    // box on the preview. Keys pressed inside its own controls (edit, undo, details) are ignored.
    <div
      className={`group relative py-3 pr-10 pl-5 transition-colors ${
        // Selected: a faint blue tint plus a firm outline and left bar, so it stays obvious
        // without colouring the block.
        selected
          ? 'bg-wash-sky shadow-[inset_5px_0_0_var(--color-sky-ink)] ring-2 ring-sky-ink/40 ring-inset'
          : highlighted
            ? 'bg-cream'
            : ''
      } ${canLocate ? 'cursor-pointer focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-bronze' : ''}`}
      onClick={canLocate ? onSelect : undefined}
      onKeyDown={
        canLocate
          ? (event) => {
              if (event.target !== event.currentTarget) return
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault()
                onSelect?.()
              }
            }
          : undefined
      }
      tabIndex={canLocate ? 0 : undefined}
      aria-current={canLocate && selected ? 'true' : undefined}
      aria-describedby={canLocate ? hintId : undefined}
      onMouseEnter={() => onHover?.(true)}
      onMouseLeave={() => onHover?.(false)}
      onFocus={(event) => {
        if (event.target === event.currentTarget) onHover?.(true)
      }}
      onBlur={(event) => {
        if (event.target === event.currentTarget) onHover?.(false)
      }}
    >
      {canLocate && (
        <span id={hintId} hidden>
          {t('elements.showOnPage', { type: typeLabel })}
        </span>
      )}
      {/* Coloured bar in the same colour as the element's box on the preview. */}
      <span
        aria-hidden
        className={`absolute top-2 bottom-2 left-1.5 w-1 rounded-full transition-opacity ${style.accent} ${
          selected || highlighted ? 'opacity-100' : 'opacity-0'
        }`}
      />
      {!editing && (
        <div className="absolute top-2.5 right-2 flex flex-col gap-1">
          {onEdit && (
            <button
              type="button"
              onClick={(event) => {
                event.stopPropagation()
                setEditing(true)
              }}
              aria-label={t('elements.correct', { type: typeLabel })}
              title={t('elements.correctTitle')}
              className={`rounded-full p-1 text-muted transition hover:bg-surface hover:text-ink ${hoverReveal}`}
            >
              <PencilLine className="size-3.5" />
            </button>
          )}
        </div>
      )}
      {showDetails && <TechnicalMeta element={element} />}
      {editing && onEdit ? (
        // Clicks inside the editor must not select the element (and close nothing by accident).
        <div onClick={(event) => event.stopPropagation()}>
          <ElementEditor
            element={element}
            onSave={(text) => {
              onEdit(text)
              setEditing(false)
            }}
            onCancel={() => setEditing(false)}
          />
        </div>
      ) : (
        <ElementContent element={element} picturesDescribed={picturesDescribed} />
      )}
      {edited && !editing && (
        <CorrectionNote
          original={{ ...element, text: originalText }}
          onRevert={onRevert}
          picturesDescribed={picturesDescribed}
        />
      )}
      <ElementFlags element={element} />
    </div>
  )
}

/** Marks a corrected element, with the OCR's original one click away and an undo. */
function CorrectionNote({
  original,
  onRevert,
  picturesDescribed,
}: {
  original: OcrElement
  onRevert?: () => void
  picturesDescribed: boolean
}) {
  const { t } = useTranslation()
  return (
    <div className="mt-1.5 pr-6" onClick={(event) => event.stopPropagation()}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="inline-flex items-center gap-1 rounded-full bg-pastel-sand px-2.5 py-0.5 text-xs font-bold text-sand-ink ring-1 ring-sand-mid/50">
          <PencilLine className="size-3" aria-hidden /> {t('correction.badge')}
        </span>
        {onRevert && (
          <button
            type="button"
            onClick={onRevert}
            className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-bold text-body transition hover:bg-pastel-sky hover:text-sky-ink"
          >
            <Undo2 className="size-3" aria-hidden /> {t('correction.undo')}
          </button>
        )}
      </div>
      <details className="mt-1">
        <summary className="cursor-pointer text-xs text-body select-none hover:text-ink">
          {t('correction.showOriginal')}
        </summary>
        <div className="mt-1 rounded-lg border border-dashed border-line bg-cream/60 py-2 pl-3 opacity-80">
          {original.text ? (
            <ElementContent element={original} picturesDescribed={picturesDescribed} />
          ) : (
            <p className="text-xs text-body">{t('correction.originalEmpty')}</p>
          )}
        </div>
      </details>
    </div>
  )
}

function ElementContent({
  element,
  picturesDescribed,
}: {
  element: OcrElement
  picturesDescribed: boolean
}) {
  switch (element.type) {
    case 'Title':
      return (
        <h3 className="pr-6 text-xl leading-snug font-bold tracking-tight text-ink">
          {element.text}
        </h3>
      )
    case 'Section-header':
      return (
        <h4 className="pr-6 text-base leading-snug font-bold text-ink">{element.text}</h4>
      )
    case 'Caption':
      return <p className="pr-6 text-sm text-body italic">{element.text}</p>
    case 'Formula':
      return <FormulaContent latex={element.text} />
    case 'Table':
      return <TableContent latex={element.text} />
    case 'Picture':
      return <PictureContent element={element} described={picturesDescribed} />
    default:
      return <TextContent element={element} />
  }
}

/** Plain text, with the engine's finer class (list item, footer, ...) shown in a familiar way. */
function TextContent({ element }: { element: OcrElement }) {
  const { t } = useTranslation()
  const raw = element.raw_type?.toLowerCase() ?? ''
  if (raw === 'list-item') {
    return (
      <p className="flex gap-2 pr-6 text-sm leading-relaxed text-body">
        <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-muted" />
        <span className="whitespace-pre-wrap">{element.text}</span>
      </p>
    )
  }
  if (raw === 'page-header' || raw === 'page-footer' || raw === 'footnote') {
    const label = t(
      raw === 'footnote'
        ? 'elements.footnote'
        : raw === 'page-header'
          ? 'elements.pageHeader'
          : 'elements.pageFooter',
    )
    return (
      <p className="pr-6 text-xs text-body">
        <span className="mr-1.5 rounded-full bg-pastel-sky px-2 py-0.5 text-[10px] font-bold tracking-wide text-sky-ink uppercase">
          {label}
        </span>
        {element.text}
      </p>
    )
  }
  return (
    <p className="pr-6 text-sm leading-relaxed whitespace-pre-wrap text-body">
      {element.text}
    </p>
  )
}

/**
 * A readable version of the formula (simple LaTeX turned into Unicode, see utils/formula.ts) with
 * the exact source one click away. React escapes the text, so formulas can never inject markup.
 */
function FormulaContent({ latex }: { latex: string }) {
  const { t } = useTranslation()
  if (!latex.trim()) return <p className="text-sm text-body">{t('elements.formulaEmpty')}</p>
  return (
    <div className="pr-6">
      <p className="rounded-panel bg-wash-rose px-4 py-3 text-center font-sans text-lg font-semibold text-ink">
        {formulaToReadable(latex)}
      </p>
      <details className="mt-1">
        <summary className="cursor-pointer text-xs text-body select-none hover:text-ink">
          {t('elements.showFormulaSource')}
        </summary>
        <code className="mt-1 block overflow-x-auto rounded-[14px] bg-cream px-3 py-2 font-mono text-xs text-body">
          {latex}
        </code>
      </details>
    </div>
  )
}

/** The table as a grid when it can be read safely, otherwise its original text. */
function TableContent({ latex }: { latex: string }) {
  const { t } = useTranslation()
  const grid = parseLatexTableGrid(latex)
  if (!grid) {
    return (
      <div className="pr-6">
        <p className="mb-1.5 text-xs text-body">{t('elements.tableComplex')}</p>
        <pre className="overflow-x-auto rounded-[14px] bg-cream p-3 font-mono text-xs whitespace-pre-wrap text-body">
          {latex || t('elements.emptyTable')}
        </pre>
      </div>
    )
  }
  return (
    <div className="pr-6">
      <DataTable rows={grid.rows} merges={grid.merges} />
      <details className="mt-1">
        <summary className="cursor-pointer text-xs text-body select-none hover:text-ink">
          {t('elements.showTableData')}
        </summary>
        <pre className="mt-1 overflow-x-auto rounded-[14px] bg-cream p-3 font-mono text-xs whitespace-pre-wrap text-body">
          {latex}
        </pre>
      </details>
    </div>
  )
}

/**
 * An image found on the page. The platform cannot show the image itself yet (crops are served
 * by the OCR service behind its API key; a backend proxy is planned), so this shows only what the
 * service actually returned: its automatic description and any text inside the image. Nothing is
 * invented when those are empty.
 */
function PictureContent({ element, described }: { element: OcrElement; described: boolean }) {
  const { t } = useTranslation()
  const src = mediaUrl(element.image_url)
  const [failed, setFailed] = useState(false)
  return (
    <div className="mr-6 space-y-2">
      {src && !failed && (
        // The crop itself, through the platform's proxy.
        <img
          src={src}
          alt={element.description || t('elements.imageAlt')}
          loading="lazy"
          onError={() => setFailed(true)}
          className="block max-h-72 max-w-full rounded-panel border border-line bg-surface object-contain"
        />
      )}
      <div className="flex gap-3 rounded-panel border border-lilac-mid/30 bg-wash-lilac px-3.5 py-3">
        {/* The placeholder icon only when the picture itself is not shown: beside the real
            picture it looked like something had not loaded. */}
        {(!src || failed) && (
          <span className="flex size-9 shrink-0 items-center justify-center rounded-[12px] bg-surface text-lilac-ink shadow-soft-sm">
            <ImageIcon className="size-4.5" aria-hidden />
          </span>
        )}
        <div className="min-w-0 text-sm">
          <p className="font-bold text-ink">{t('elements.image')}</p>
          {element.description ? (
            <p className="mt-0.5 text-body">
              <span className="text-muted">{t('elements.description')}</span>
              {element.description}
            </p>
          ) : (
            // Descriptions not asked for: say nothing (only a requested one that failed is noted).
            described && <p className="mt-0.5 text-body">{t('elements.noDescription')}</p>
          )}
          {element.text && (
            <p className="mt-1 text-xs whitespace-pre-wrap text-body">
              <span className="text-muted">{t('elements.textInImage')}</span>
              {element.text}
            </p>
          )}
          {element.image_url && (!src || failed) && (
            <p className="mt-1 text-xs text-body">{t('elements.imageUnavailable')}</p>
          )}
        </div>
      </div>
    </div>
  )
}

/** Gentle, non-technical notes when this element may need a second look. */
function ElementFlags({ element }: { element: OcrElement }) {
  const { t } = useTranslation()
  const lowConfidence = element.confidence !== null && element.confidence < LOW_CONFIDENCE
  if (!element.truncated && !lowConfidence) return null
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {element.truncated && (
        <span className="inline-flex items-center gap-1 rounded-full bg-pastel-butter px-2.5 py-1 text-xs font-semibold text-butter-ink ring-1 ring-butter-mid/60">
          <Scissors className="size-3" aria-hidden /> {t('elements.flagCutOff')}
        </span>
      )}
      {lowConfidence && (
        <span className="inline-flex items-center gap-1 rounded-full bg-pastel-butter px-2.5 py-1 text-xs font-semibold text-butter-ink ring-1 ring-butter-mid/60">
          <CircleAlert className="size-3" aria-hidden /> {t('elements.flagCheck')}
        </span>
      )}
    </div>
  )
}

function TechnicalMeta({ element }: { element: OcrElement }) {
  const { bbox } = element
  return (
    <p className="mb-1 flex flex-wrap gap-x-2 pr-6 font-mono text-[11px] text-body">
      <span>{element.type}</span>
      {element.raw_type && <span>raw:{element.raw_type}</span>}
      <span>{element.ocr_source}</span>
      {element.confidence !== null && <span>conf:{element.confidence.toFixed(2)}</span>}
      {element.truncated && <span className="text-butter-ink">truncated</span>}
      <span>
        bbox:[{bbox.xmin.toFixed(2)}, {bbox.ymin.toFixed(2)}, {bbox.xmax.toFixed(2)},{' '}
        {bbox.ymax.toFixed(2)}]
      </span>
      {element.image_url && <span>crop:{element.image_url}</span>}
    </p>
  )
}
