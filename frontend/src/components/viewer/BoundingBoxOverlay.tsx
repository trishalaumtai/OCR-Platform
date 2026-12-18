import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { OcrElement } from '../../types/ocr'
import { bboxToPercentStyle, usableBBox } from '../../utils/bbox'
import { isTinyPicture } from '../../utils/pictures'
import { ELEMENT_STYLES, elementLabelKey } from './elementStyles'

interface BoundingBoxOverlayProps {
  elements: OcrElement[]
  /** Index (within `elements`) of the selected element, or null. */
  selectedIndex: number | null
  /** Index of the element under the mouse in the result list, or null. */
  hoveredIndex: number | null
  onSelect: (index: number) => void
  onHover: (index: number | null) => void
}

/**
 * Draws one box per element on top of a preview page.
 *
 * Rendered through DocumentPreview's `renderOverlay` slot, inside a page-sized, position:relative
 * layer. Boxes are positioned in percentages of that layer (see utils/bbox.ts), so they follow the
 * page at every zoom level and window size without any measuring. Elements whose box is missing or
 * invalid are simply not drawn; they still appear in the result list.
 *
 * Read-only by design: boxes can be selected, not moved or resized.
 */
export function BoundingBoxOverlay({
  elements,
  selectedIndex,
  hoveredIndex,
  onSelect,
  onHover,
}: BoundingBoxOverlayProps) {
  const { t } = useTranslation()
  const selectedRef = useRef<HTMLButtonElement | null>(null)

  // When an element is selected in the result list, bring its box into view in the preview.
  useEffect(() => {
    selectedRef.current?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' })
  }, [selectedIndex])

  return (
    <>
      {elements.map((element, index) => {
        const box = usableBBox(element.bbox)
        if (!box || isTinyPicture(element)) return null // icons are not listed (finding 3.5)
        const style = ELEMENT_STYLES[element.type] ?? ELEMENT_STYLES.Text
        const selected = index === selectedIndex
        const highlighted = selected || index === hoveredIndex
        // The snippet is OCR text, quoted as-is; only the surrounding words are translated.
        const snippet = (element.text || element.description).slice(0, 60)
        const type = t(elementLabelKey(element.type))
        return (
          <button
            key={index}
            ref={selected ? selectedRef : undefined}
            type="button"
            data-bbox-index={index}
            onClick={() => onSelect(index)}
            onMouseEnter={() => onHover(index)}
            onMouseLeave={() => onHover(null)}
            aria-pressed={selected}
            aria-label={
              snippet
                ? t('elements.boxLabel', { type, snippet })
                : t('elements.boxLabelEmpty', { type })
            }
            title={t('elements.boxTitle', { type })}
            style={bboxToPercentStyle(box)}
            className={`focus-visible:outline-bronze-strong pointer-events-auto absolute cursor-pointer rounded-[4px] border transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 ${
              highlighted ? `${style.boxSelected} border-2 ring-4` : `${style.box} hover:border-2`
            }`}
          />
        )
      })}
    </>
  )
}
