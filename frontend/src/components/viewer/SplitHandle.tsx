import { useRef, useState, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { SPLIT_DEFAULT, SPLIT_MAX, SPLIT_MIN, splitAt } from '../../utils/split'

/**
 * The bar between the original document and the result. Drag it (mouse, pen or touch) to give
 * either side more room; the arrow keys move it in steps, Home/End go to the limits, and a
 * double-click puts it back in the middle. Only shown when the two sit side by side.
 */
export function SplitHandle({
  container,
  split,
  onChange,
}: {
  /** The grid holding both panels: the split is measured across it. */
  container: RefObject<HTMLElement | null>
  split: number
  onChange: (percent: number, remember?: boolean) => void
}) {
  const { t } = useTranslation()
  const [dragging, setDragging] = useState(false)
  const latest = useRef(split)

  const follow = (clientX: number) => {
    const rect = container.current?.getBoundingClientRect()
    if (!rect) return
    latest.current = splitAt(clientX, rect.left, rect.width)
    onChange(latest.current, false)
  }

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={t('review.resizePanels')}
      aria-valuemin={SPLIT_MIN}
      aria-valuemax={SPLIT_MAX}
      aria-valuenow={split}
      tabIndex={0}
      title={t('review.resizePanelsTitle')}
      className="group focus-visible:outline-bronze-strong hidden cursor-col-resize touch-none justify-center self-stretch rounded-full select-none focus-visible:outline-2 @xl:flex"
      onPointerDown={(event) => {
        if (event.button !== 0) return
        event.preventDefault()
        event.currentTarget.setPointerCapture(event.pointerId)
        latest.current = split
        setDragging(true)
      }}
      onPointerMove={(event) => {
        if (dragging) follow(event.clientX)
      }}
      onPointerUp={(event) => {
        if (!dragging) return
        event.currentTarget.releasePointerCapture(event.pointerId)
        setDragging(false)
        onChange(latest.current)
      }}
      onPointerCancel={() => {
        setDragging(false)
        onChange(latest.current)
      }}
      onDoubleClick={() => onChange(SPLIT_DEFAULT)}
      onKeyDown={(event) => {
        const step = event.shiftKey ? 10 : 5
        if (event.key === 'ArrowLeft') onChange(split - step)
        else if (event.key === 'ArrowRight') onChange(split + step)
        else if (event.key === 'Home') onChange(SPLIT_MIN)
        else if (event.key === 'End') onChange(SPLIT_MAX)
        else return
        event.preventDefault()
      }}
    >
      {/* Just a bar, the full height: it widens and turns amber under the mouse. */}
      <div
        className={`rounded-full transition-all ${
          dragging ? 'bg-amber w-1.5' : 'bg-line group-hover:bg-amber/70 w-1 group-hover:w-1.5'
        }`}
      />
    </div>
  )
}
