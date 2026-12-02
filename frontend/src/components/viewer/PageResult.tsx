import type { OcrPage } from '../../types/ocr'
import { QUALITY_LABELS } from '../../utils/plainLanguage'
import { ElementBlock } from './ElementBlock'
import { QualityBadge } from './QualityBadge'

/** One page in the "Document" view. */
export function PageResult({ page, showDetails }: { page: OcrPage; showDetails: boolean }) {
  return (
    <section className="card">
      <header className="flex flex-wrap items-center gap-2 border-b border-stone-200 px-4 py-2.5">
        <h3 className="text-sm font-semibold">Page {page.page_number + 1}</h3>
        <QualityBadge quality={page.quality} />
        {page.quality !== 'ok' && (
          <span className="text-xs text-stone-500">{QUALITY_LABELS[page.quality].hint}</span>
        )}
        {showDetails && (
          <span className="ml-auto font-mono text-[11px] text-stone-400">
            quality:{page.quality} · text_layer:{String(page.text_layer_available)}
            {page.trimmed && ` · trimmed:${page.trimmed.rule}/${page.trimmed.mode}`}
          </span>
        )}
      </header>
      {page.elements.length === 0 ? (
        <p className="px-4 py-6 text-center text-sm text-stone-500">
          Nothing was found on this page.
        </p>
      ) : (
        <div className="divide-y divide-stone-100 py-1">
          {page.elements.map((element, index) => (
            <ElementBlock key={index} element={element} showDetails={showDetails} />
          ))}
        </div>
      )}
    </section>
  )
}
