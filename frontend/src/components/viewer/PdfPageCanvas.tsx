import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { PDFPageProxy } from '../../lib/pdf'

/** Upper bound on canvas pixels. Very large canvases fail silently in some browsers (notably Safari). */
const MAX_CANVAS_PIXELS = 16_000_000

/**
 * Draws one PDF page into a <canvas> at `scale` (CSS pixels per PDF point).
 * The canvas is rendered at the screen's pixel density so text stays sharp on
 * high-DPI displays. A render still running when the page or zoom changes is cancelled.
 */
export function PdfPageCanvas({
  page,
  scale,
  onRenderError,
}: {
  page: PDFPageProxy
  scale: number
  onRenderError: () => void
}) {
  const { t } = useTranslation()
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const onErrorRef = useRef(onRenderError)
  useEffect(() => {
    onErrorRef.current = onRenderError
  })

  const { width, height } = page.getViewport({ scale })

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    let pixelRatio = window.devicePixelRatio || 1
    if (width * height * pixelRatio ** 2 > MAX_CANVAS_PIXELS) {
      pixelRatio = Math.sqrt(MAX_CANVAS_PIXELS / (width * height))
    }
    const viewport = page.getViewport({ scale: scale * pixelRatio })
    canvas.width = Math.floor(viewport.width)
    canvas.height = Math.floor(viewport.height)
    const task = page.render({ canvas, viewport })
    task.promise.catch((error: { name?: string }) => {
      if (error?.name !== 'RenderingCancelledException') onErrorRef.current()
    })
    return () => task.cancel()
  }, [page, scale, width, height])

  return (
    <canvas
      ref={canvasRef}
      style={{ width, height }}
      className="block bg-white"
      aria-label={t('common.page', { page: page.pageNumber })}
      role="img"
    />
  )
}
