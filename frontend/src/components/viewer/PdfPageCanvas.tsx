import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { PDFPageProxy } from '../../lib/pdf'

/** Upper bound on canvas pixels. Very large canvases fail silently in some browsers (notably Safari). */
const MAX_CANVAS_PIXELS = 16_000_000

/**
 * Draws one PDF page into a <canvas> at `scale` (CSS pixels per PDF point).
 * The canvas is rendered at the screen's pixel density so text stays sharp on
 * high-DPI displays. A render still running when the page or zoom changes is cancelled, and the
 * previous picture stays up until the new one is finished.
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
  const density = useDevicePixelRatio()

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    let pixelRatio = density
    if (width * height * pixelRatio ** 2 > MAX_CANVAS_PIXELS) {
      pixelRatio = Math.sqrt(MAX_CANVAS_PIXELS / (width * height))
    }
    const viewport = page.getViewport({ scale: scale * pixelRatio })
    // Draw off screen and swap the finished picture in: resizing the visible canvas would wipe it,
    // and while zooming (pinch, Ctrl + scroll) the page would keep flashing blank. Until the new
    // picture is ready the old one is shown stretched to the new size.
    const offscreen = document.createElement('canvas')
    offscreen.width = Math.floor(viewport.width)
    offscreen.height = Math.floor(viewport.height)
    let cancelled = false
    const task = page.render({ canvas: offscreen, viewport })
    task.promise.then(
      () => {
        if (cancelled) return
        canvas.width = offscreen.width
        canvas.height = offscreen.height
        canvas.getContext('2d')?.drawImage(offscreen, 0, 0)
      },
      (error: { name?: string }) => {
        if (error?.name !== 'RenderingCancelledException') onErrorRef.current()
      },
    )
    return () => {
      cancelled = true
      task.cancel()
    }
  }, [page, scale, width, height, density])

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

/**
 * The screen's pixel density, updated when it changes while the page is open (browser zoom,
 * a display-scaling change, or the window moved to another screen), so the page is redrawn sharp
 * even when its size in CSS pixels stays the same.
 */
function useDevicePixelRatio(): number {
  const [ratio, setRatio] = useState(() => window.devicePixelRatio || 1)
  useEffect(() => {
    const update = () => setRatio(window.devicePixelRatio || 1)
    // Browser zoom also fires a resize; moving to another screen only changes the media query.
    window.addEventListener('resize', update)
    const query =
      typeof window.matchMedia === 'function'
        ? window.matchMedia(`(resolution: ${ratio}dppx)`)
        : null
    query?.addEventListener('change', update)
    return () => {
      window.removeEventListener('resize', update)
      query?.removeEventListener('change', update)
    }
  }, [ratio])
  return ratio
}
