import { ImageIcon } from 'lucide-react'
import type { OcrElement } from '../../types/ocr'
import { parseLatexTable, stripFormulaDelimiters } from '../../utils/latexTable'
import { DataTable } from './DataTable'

/**
 * One recognised element, shown the way a reader expects (headings as headings,
 * tables as tables). Formulas are shown as their source text until KaTeX rendering
 * arrives in Week 2. With ``showDetails``, the technical metadata is shown too.
 */
export function ElementBlock({
  element,
  showDetails,
}: {
  element: OcrElement
  showDetails: boolean
}) {
  return (
    <div className="px-4 py-2.5">
      {showDetails && <TechnicalMeta element={element} />}
      <ElementContent element={element} />
    </div>
  )
}

function ElementContent({ element }: { element: OcrElement }) {
  switch (element.type) {
    case 'Title':
      return <p className="text-lg font-semibold text-stone-800">{element.text}</p>
    case 'Section-header':
      return <p className="text-base font-semibold text-stone-800">{element.text}</p>
    case 'Caption':
      return <p className="text-sm text-stone-600 italic">{element.text}</p>
    case 'Formula':
      return (
        <p className="rounded bg-stone-50 px-3 py-2 text-center font-mono text-sm text-stone-800">
          {stripFormulaDelimiters(element.text)}
        </p>
      )
    case 'Table': {
      const rows = parseLatexTable(element.text)
      return rows ? (
        <DataTable rows={rows} />
      ) : (
        <pre className="overflow-x-auto rounded bg-stone-50 p-2 font-mono text-xs whitespace-pre-wrap">
          {element.text}
        </pre>
      )
    }
    case 'Picture':
      return (
        <div className="flex gap-3 rounded border border-stone-200 bg-stone-50 px-3 py-2.5">
          <ImageIcon className="mt-0.5 size-4 shrink-0 text-stone-400" aria-hidden />
          <div className="text-sm">
            <p className="font-medium text-stone-700">Image</p>
            {element.description && <p className="mt-0.5 text-stone-600">{element.description}</p>}
            {element.text && (
              <p className="mt-0.5 text-xs text-stone-500">Text in image: {element.text}</p>
            )}
          </div>
        </div>
      )
    default:
      return <p className="text-sm whitespace-pre-wrap text-stone-800">{element.text}</p>
  }
}

function TechnicalMeta({ element }: { element: OcrElement }) {
  const { bbox } = element
  return (
    <p className="mb-1 flex flex-wrap gap-x-2 font-mono text-[11px] text-stone-400">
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
