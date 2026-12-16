import {
  ChevronLeft,
  ChevronRight,
  Maximize,
  Maximize2,
  Minimize2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { MAX_ZOOM, MIN_ZOOM, nextZoom } from '../../utils/zoom'

interface PreviewToolbarProps {
  zoom: number
  onZoomChange: (zoom: number) => void
  /** Back to 100%: the whole page fits. */
  onFit: () => void
  /** Present for multi-page documents only. */
  pages?: { index: number; count: number; onChange: (index: number) => void }
  /** Present when the browser allows full screen. */
  fullScreen?: { active: boolean; toggle: () => void }
  disabled?: boolean
}

const buttonClass =
  'inline-flex size-8 shrink-0 items-center justify-center rounded-full text-body transition hover:bg-pastel-sky hover:text-sky-ink disabled:pointer-events-none disabled:opacity-40'

export function PreviewToolbar({
  zoom,
  onZoomChange,
  onFit,
  pages,
  fullScreen,
  disabled,
}: PreviewToolbarProps) {
  const { t } = useTranslation()
  const fitted = Math.abs(zoom - 1) < 1e-6
  return (
    <div className="border-sky-mid/30 bg-cream @container flex min-h-11 flex-wrap items-center justify-between gap-x-2 gap-y-1 border-b px-2.5 py-1 text-sm">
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
            <span
              className="text-ink min-w-24 text-center font-semibold tabular-nums"
              aria-live="polite"
            >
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
      <p className="text-body hidden text-xs @lg:block">{t('preview.hint')}</p>
      <div className="flex flex-wrap items-center gap-1">
        <button
          type="button"
          className={buttonClass}
          onClick={() => onZoomChange(nextZoom(zoom, -1))}
          disabled={disabled || zoom <= MIN_ZOOM}
          aria-label={t('preview.zoomOut')}
          title={`${t('preview.zoomOut')} (−)`}
        >
          <ZoomOut className="size-4" />
        </button>
        <span
          className="text-ink w-12 text-center font-semibold tabular-nums"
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
          title={`${t('preview.zoomIn')} (+)`}
        >
          <ZoomIn className="size-4" />
        </button>
        <span className="bg-line mx-1 h-5 w-px" aria-hidden />
        <button
          type="button"
          className={`${buttonClass} w-auto gap-1 px-2.5 text-xs font-bold`}
          onClick={onFit}
          disabled={disabled || fitted}
          aria-label={t('preview.fitPage')}
          title={`${t('preview.fitPageTitle')} (0)`}
        >
          <Maximize className="size-3.5" aria-hidden />
          <span className="hidden @md:inline">{t('preview.fitPage')}</span>
        </button>
        {fullScreen && (
          <button
            type="button"
            className={buttonClass}
            onClick={fullScreen.toggle}
            aria-label={fullScreen.active ? t('preview.exitFullScreen') : t('preview.fullScreen')}
            title={fullScreen.active ? t('preview.exitFullScreen') : t('preview.fullScreen')}
          >
            {fullScreen.active ? (
              <Minimize2 className="size-4" aria-hidden />
            ) : (
              <Maximize2 className="size-4" aria-hidden />
            )}
          </button>
        )}
      </div>
    </div>
  )
}
