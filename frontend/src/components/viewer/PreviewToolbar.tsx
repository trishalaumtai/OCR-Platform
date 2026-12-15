import { ChevronLeft, ChevronRight, Maximize, ZoomIn, ZoomOut } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { MAX_ZOOM, MIN_ZOOM, nextZoom } from '../../utils/zoom'

interface PreviewToolbarProps {
  zoom: number
  onZoomChange: (zoom: number) => void
  /** Present for multi-page documents only. */
  pages?: { index: number; count: number; onChange: (index: number) => void }
  disabled?: boolean
}

const buttonClass =
  'inline-flex size-8 items-center justify-center rounded-full text-body transition hover:bg-pastel-sky hover:text-sky-ink disabled:pointer-events-none disabled:opacity-40'

export function PreviewToolbar({ zoom, onZoomChange, pages, disabled }: PreviewToolbarProps) {
  const { t } = useTranslation()
  return (
    <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-2 border-b border-sky-mid/30 bg-linear-to-r from-cream/60 via-surface to-pastel-sky/30 px-2.5 py-1 text-sm">
      <div className="flex items-center gap-1">
        {pages && (
          <>
            <button
              type="button"
              className={buttonClass}
              onClick={() => pages.onChange(pages.index - 1)}
              disabled={disabled || pages.index <= 0}
              aria-label={t('common.previousPage')}
              title={t('common.previousPage')}
            >
              <ChevronLeft className="size-4" />
            </button>
            <span className="min-w-24 text-center font-semibold text-ink tabular-nums" aria-live="polite">
              {t('common.pageOf', { page: pages.index + 1, count: pages.count })}
            </span>
            <button
              type="button"
              className={buttonClass}
              onClick={() => pages.onChange(pages.index + 1)}
              disabled={disabled || pages.index >= pages.count - 1}
              aria-label={t('common.nextPage')}
              title={t('common.nextPage')}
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
          aria-label={t('preview.zoomOut')}
          title={t('preview.zoomOut')}
        >
          <ZoomOut className="size-4" />
        </button>
        <span
          className="w-12 text-center font-semibold text-ink tabular-nums"
          title={t('preview.zoomTitle')}
        >
          {Math.round(zoom * 100)}%
        </span>
        <button
          type="button"
          className={buttonClass}
          onClick={() => onZoomChange(nextZoom(zoom, 1))}
          disabled={disabled || zoom >= MAX_ZOOM}
          aria-label={t('preview.zoomIn')}
          title={t('preview.zoomIn')}
        >
          <ZoomIn className="size-4" />
        </button>
        <button
          type="button"
          className={`${buttonClass} ml-1 w-auto gap-1 px-3 text-xs font-bold`}
          onClick={() => onZoomChange(1)}
          disabled={disabled || zoom === 1}
          title={t('preview.fitTitle')}
        >
          <Maximize className="size-3.5" aria-hidden /> {t('preview.fit')}
        </button>
      </div>
    </div>
  )
}
