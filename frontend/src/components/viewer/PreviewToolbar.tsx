import { ChevronLeft, ChevronRight, Maximize, ZoomIn, ZoomOut } from 'lucide-react'
import { MAX_ZOOM, MIN_ZOOM, nextZoom } from '../../utils/zoom'

interface PreviewToolbarProps {
  zoom: number
  onZoomChange: (zoom: number) => void
  /** Present for multi-page documents only. */
  pages?: { index: number; count: number; onChange: (index: number) => void }
  disabled?: boolean
}

const buttonClass =
  'inline-flex size-7 items-center justify-center rounded text-stone-600 hover:bg-stone-100 hover:text-stone-800 disabled:pointer-events-none disabled:opacity-40'

export function PreviewToolbar({ zoom, onZoomChange, pages, disabled }: PreviewToolbarProps) {
  return (
    <div className="flex min-h-10 flex-wrap items-center justify-between gap-x-2 border-b border-stone-200 bg-white px-2 py-1 text-sm">
      <div className="flex items-center gap-1">
        {pages && (
          <>
            <button
              type="button"
              className={buttonClass}
              onClick={() => pages.onChange(pages.index - 1)}
              disabled={disabled || pages.index <= 0}
              aria-label="Previous page"
              title="Previous page"
            >
              <ChevronLeft className="size-4" />
            </button>
            <span className="min-w-24 text-center text-stone-700 tabular-nums" aria-live="polite">
              Page {pages.index + 1} of {pages.count}
            </span>
            <button
              type="button"
              className={buttonClass}
              onClick={() => pages.onChange(pages.index + 1)}
              disabled={disabled || pages.index >= pages.count - 1}
              aria-label="Next page"
              title="Next page"
            >
              <ChevronRight className="size-4" />
            </button>
          </>
        )}
      </div>
      <div className="flex items-center gap-1">
        <button
          type="button"
          className={buttonClass}
          onClick={() => onZoomChange(nextZoom(zoom, -1))}
          disabled={disabled || zoom <= MIN_ZOOM}
          aria-label="Zoom out"
          title="Zoom out"
        >
          <ZoomOut className="size-4" />
        </button>
        <span
          className="w-12 text-center text-stone-700 tabular-nums"
          title="Relative to fitting the whole page"
        >
          {Math.round(zoom * 100)}%
        </span>
        <button
          type="button"
          className={buttonClass}
          onClick={() => onZoomChange(nextZoom(zoom, 1))}
          disabled={disabled || zoom >= MAX_ZOOM}
          aria-label="Zoom in"
          title="Zoom in"
        >
          <ZoomIn className="size-4" />
        </button>
        <button
          type="button"
          className={`${buttonClass} ml-1 w-auto gap-1 px-2 text-xs font-medium`}
          onClick={() => onZoomChange(1)}
          disabled={disabled || zoom === 1}
          title="Fit the whole page in the preview"
        >
          <Maximize className="size-3.5" aria-hidden /> Fit
        </button>
      </div>
    </div>
  )
}
