import { CircleAlert, Crosshair, ImageIcon, Scissors } from 'lucide-react'
import type { OcrElement } from '../../types/ocr'
import { usableBBox } from '../../utils/bbox'
import { formulaToReadable } from '../../utils/formula'
import { parseLatexTable } from '../../utils/latexTable'
import { DataTable } from './DataTable'
import { ELEMENT_STYLES } from './elementStyles'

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
}

/**
 * One recognised element, shown the way a reader expects: headings as headings, paragraphs as
 * text, tables as tables, formulas in readable form, images as a described placeholder.
 * Technical metadata appears only with "Technical details" on.
 */
export function ElementBlock({
  element,
  showDetails,
  selected = false,
  highlighted = false,
  onSelect,
  onHover,
  picturesDescribed = true,
}: ElementBlockProps) {
  const style = ELEMENT_STYLES[element.type] ?? ELEMENT_STYLES.Text
  const canLocate = Boolean(onSelect) && usableBBox(element.bbox) !== null

  return (
    <div
      className={`group relative py-3 pr-4 pl-5 transition-colors ${
        selected ? 'bg-brand-50/70' : highlighted ? 'bg-stone-50' : ''
      } ${canLocate ? 'cursor-pointer' : ''}`}
      onClick={canLocate ? onSelect : undefined}
      onMouseEnter={() => onHover?.(true)}
      onMouseLeave={() => onHover?.(false)}
    >
      {/* Coloured bar in the same colour as the element's box on the preview. */}
      <span
        aria-hidden
        className={`absolute top-2 bottom-2 left-1.5 w-1 rounded-full transition-opacity ${style.accent} ${
          selected || highlighted ? 'opacity-100' : 'opacity-0'
        }`}
      />
      {canLocate && (
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation()
            onSelect?.()
          }}
          aria-pressed={selected}
          aria-label={`Show this ${style.label.toLowerCase()} on the page`}
          title="Show on the page"
          className={`absolute top-2.5 right-2 rounded-full p-1 text-stone-400 transition hover:bg-white hover:text-stone-700 focus-visible:opacity-100 ${
            selected ? 'text-brand-700 opacity-100' : 'opacity-0 group-hover:opacity-100'
          }`}
        >
          <Crosshair className="size-3.5" />
        </button>
      )}
      {showDetails && <TechnicalMeta element={element} />}
      <ElementContent element={element} picturesDescribed={picturesDescribed} />
      <ElementFlags element={element} />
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
        <h3 className="pr-6 text-xl leading-snug font-bold tracking-tight text-stone-800">
          {element.text}
        </h3>
      )
    case 'Section-header':
      return (
        <h4 className="pr-6 text-base leading-snug font-bold text-stone-800">{element.text}</h4>
      )
    case 'Caption':
      return <p className="pr-6 text-sm text-stone-600 italic">{element.text}</p>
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
  const raw = element.raw_type?.toLowerCase() ?? ''
  if (raw === 'list-item') {
    return (
      <p className="flex gap-2 pr-6 text-sm leading-relaxed text-stone-800">
        <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-stone-400" />
        <span className="whitespace-pre-wrap">{element.text}</span>
      </p>
    )
  }
  if (raw === 'page-header' || raw === 'page-footer' || raw === 'footnote') {
    const label =
      raw === 'footnote' ? 'Footnote' : raw === 'page-header' ? 'Page header' : 'Page footer'
    return (
      <p className="pr-6 text-xs text-stone-500">
        <span className="mr-1.5 rounded-full bg-stone-100 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-stone-500 uppercase">
          {label}
        </span>
        {element.text}
      </p>
    )
  }
  return (
    <p className="pr-6 text-sm leading-relaxed whitespace-pre-wrap text-stone-800">
      {element.text}
    </p>
  )
}

/**
 * A readable version of the formula (simple LaTeX turned into Unicode, see utils/formula.ts) with
 * the exact source one click away. React escapes the text, so formulas can never inject markup.
 */
function FormulaContent({ latex }: { latex: string }) {
  if (!latex.trim()) return <p className="text-sm text-stone-500">Formula (no text recognised)</p>
  return (
    <div className="pr-6">
      <p className="rounded-xl bg-rose-50/60 px-4 py-3 text-center font-serif text-lg text-stone-800">
        {formulaToReadable(latex)}
      </p>
      <details className="mt-1">
        <summary className="cursor-pointer text-xs text-stone-500 select-none hover:text-stone-700">
          Show formula source (LaTeX)
        </summary>
        <code className="mt-1 block overflow-x-auto rounded-lg bg-stone-50 px-3 py-2 font-mono text-xs text-stone-700">
          {latex}
        </code>
      </details>
    </div>
  )
}

/** The table as a grid when it can be read safely, otherwise its original text. */
function TableContent({ latex }: { latex: string }) {
  const rows = parseLatexTable(latex)
  if (!rows) {
    return (
      <div className="pr-6">
        <p className="mb-1.5 text-xs text-stone-500">
          This table has a complex layout and is shown in its original form.
        </p>
        <pre className="overflow-x-auto rounded-lg bg-stone-50 p-3 font-mono text-xs whitespace-pre-wrap">
          {latex || '(empty table)'}
        </pre>
      </div>
    )
  }
  return (
    <div className="pr-6">
      <DataTable rows={rows} />
      <details className="mt-1">
        <summary className="cursor-pointer text-xs text-stone-500 select-none hover:text-stone-700">
          Show original table data
        </summary>
        <pre className="mt-1 overflow-x-auto rounded-lg bg-stone-50 p-3 font-mono text-xs whitespace-pre-wrap">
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
  return (
    <div className="mr-6 flex gap-3 rounded-xl border border-violet-100 bg-violet-50/50 px-3.5 py-3">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-white text-violet-500 shadow-xs">
        <ImageIcon className="size-4.5" aria-hidden />
      </span>
      <div className="min-w-0 text-sm">
        <p className="font-semibold text-stone-800">Image</p>
        {element.description ? (
          <p className="mt-0.5 text-stone-700">
            <span className="text-stone-500">Description: </span>
            {element.description}
          </p>
        ) : described ? (
          <p className="mt-0.5 text-stone-500">No description could be made for this image.</p>
        ) : (
          <p className="mt-0.5 text-stone-500">
            Image descriptions were not requested. Choose &ldquo;Accessible version&rdquo; to get
            them.
          </p>
        )}
        {element.text && (
          <p className="mt-1 text-xs whitespace-pre-wrap text-stone-600">
            <span className="text-stone-500">Text in the image: </span>
            {element.text}
          </p>
        )}
        {element.image_url && (
          <p className="mt-1 text-xs text-stone-500">
            A copy of this image was saved by the OCR service; showing it here is not connected yet.
          </p>
        )}
      </div>
    </div>
  )
}

/** Gentle, non-technical notes when this element may need a second look. */
function ElementFlags({ element }: { element: OcrElement }) {
  const lowConfidence = element.confidence !== null && element.confidence < LOW_CONFIDENCE
  if (!element.truncated && !lowConfidence) return null
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {element.truncated && (
        <span className="inline-flex items-center gap-1 rounded-full bg-orange-50 px-2 py-0.5 text-xs text-orange-800">
          <Scissors className="size-3" aria-hidden /> This part may be cut off
        </span>
      )}
      {lowConfidence && (
        <span className="inline-flex items-center gap-1 rounded-full bg-orange-50 px-2 py-0.5 text-xs text-orange-800">
          <CircleAlert className="size-3" aria-hidden /> Please check this text against the original
        </span>
      )}
    </div>
  )
}

function TechnicalMeta({ element }: { element: OcrElement }) {
  const { bbox } = element
  return (
    <p className="mb-1 flex flex-wrap gap-x-2 pr-6 font-mono text-[11px] text-stone-400">
      <span>{element.type}</span>
      {element.raw_type && <span>raw:{element.raw_type}</span>}
      <span>{element.ocr_source}</span>
      {element.confidence !== null && <span>conf:{element.confidence.toFixed(2)}</span>}
      {element.truncated && <span className="text-orange-700">truncated</span>}
      <span>
        bbox:[{bbox.xmin.toFixed(2)}, {bbox.ymin.toFixed(2)}, {bbox.xmax.toFixed(2)},{' '}
        {bbox.ymax.toFixed(2)}]
      </span>
      {element.image_url && <span>crop:{element.image_url}</span>}
    </p>
  )
}
