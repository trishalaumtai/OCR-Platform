import { FileImage, FileWarning, LoaderCircle } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useElementSize } from '../../hooks/useElementSize'
import { useObjectUrl } from '../../hooks/useObjectUrl'
import { usePdfDocument } from '../../hooks/usePdfDocument'
import { usePdfPage } from '../../hooks/usePdfPage'
import type { PDFDocumentProxy } from '../../lib/pdf'
import { translate } from '../../i18n/i18n'
import { fileId } from '../../utils/fileIdentity'
import { describeFileType, previewKind } from '../../utils/fileValidation'
import { formatBytes } from '../../utils/format'
import { anchoredScroll, clampZoom, fitScale, nextZoom, wheelZoom } from '../../utils/zoom'
import { PdfPasswordField } from '../upload/PdfPasswordField'
import { PdfPageCanvas } from './PdfPageCanvas'
import { PreviewToolbar } from './PreviewToolbar'

/** What an overlay (e.g. Week 2 bounding boxes) needs to position itself on a page. */
export interface PreviewPageInfo {
  /** Zero-based, like `page_number` in the OCR result. */
  pageIndex: number
  /** Displayed size in CSS pixels. OCR bboxes are 0..1 fractions of this. */
  width: number
  height: number
}

interface DocumentPreviewProps {
  file: File | null
  /**
   * Optional layer drawn on top of the visible page, sized exactly to it. Not used yet;
   * the Week 2 review viewer will draw bounding boxes here.
   */
  renderOverlay?: (page: PreviewPageInfo) => ReactNode
  /** Height of the preview area. */
  className?: string
  /**
   * Zero-based page to show. When set, the page is "controlled" by the parent (the review page
   * keeps the preview and the OCR result on the same page); the preview's own arrows then call
   * `onPageChange` instead of changing page themselves. Without it the preview pages on its own.
   */
  pageIndex?: number
  onPageChange?: (pageIndex: number) => void
  /**
   * Password-protected PDFs, controlled by the parent (the upload page): the password to open it
   * with, and what happened. Without `onPdfLocked` the preview asks for the password itself
   * (to view it only).
   */
  pdfPassword?: string | null
  onPdfLocked?: (reason: 'password' | 'password_incorrect') => void
  onPdfOpened?: (password: string | null) => void
}

type PageControl = Pick<DocumentPreviewProps, 'pageIndex' | 'onPageChange'>

/**
 * Shows the original document exactly as selected: nothing is uploaded and nothing is
 * altered (no contrast, deskew or other preprocessing; that is the OCR service's job).
 *
 * - PDFs: drawn page by page with PDF.js, with page navigation and zoom.
 * - Images: shown with <img>, keeping the aspect ratio, with zoom.
 * - Formats the browser cannot show (usually TIFF outside Safari): a file information
 *   card. The file can still be processed.
 */
export function DocumentPreview({
  file,
  renderOverlay,
  className = 'h-[min(70vh,720px)] min-h-[360px]',
  pageIndex,
  onPageChange,
  pdfPassword,
  onPdfLocked,
  onPdfOpened,
}: DocumentPreviewProps) {
  const { t } = useTranslation()
  if (!file) {
    return (
      <PreviewMessage className={className} icon={<FileImage className="text-peach-ink size-8" />}>
        {t('preview.selectDocument')}
      </PreviewMessage>
    )
  }
  // A key per file: zoom, page number and loading state reset when the file changes.
  const kind = previewKind(file.name)
  if (kind === 'pdf') {
    return (
      <PdfPreview
        key={fileId(file)}
        file={file}
        renderOverlay={renderOverlay}
        className={className}
        pageIndex={pageIndex}
        onPageChange={onPageChange}
        password={pdfPassword}
        onLocked={onPdfLocked}
        onOpened={onPdfOpened}
      />
    )
  }
  if (kind === 'image') {
    return (
      <ImagePreview
        key={fileId(file)}
        file={file}
        renderOverlay={renderOverlay}
        className={className}
        pageIndex={pageIndex}
      />
    )
  }
  return <PreviewUnavailable file={file} className={className} />
}

// --- Images ---

function ImagePreview({
  file,
  renderOverlay,
  className,
  pageIndex = 0,
}: {
  file: File
  renderOverlay?: DocumentPreviewProps['renderOverlay']
  className: string
  pageIndex?: number
}) {
  const { t } = useTranslation()
  const url = useObjectUrl(file)
  const [natural, setNatural] = useState<{ width: number; height: number } | null>(null)
  const [failed, setFailed] = useState(false)

  if (failed) return <PreviewUnavailable file={file} className={className} />

  return (
    <PreviewShell className={className} disabled={!natural}>
      {({ available, zoom }) => {
        if (!url) return null
        // An image is one page; the result may have more.
        if (pageIndex > 0) return <PageNotInPreview pageIndex={pageIndex} pageCount={1} />
        // Small images stay at their natural size rather than being blown up.
        const scale = natural ? fitScale(natural, available, false) * zoom : 0
        const width = natural ? natural.width * scale : 0
        const height = natural ? natural.height * scale : 0
        return (
          <PageFrame
            width={width}
            height={height}
            hidden={!natural}
            overlay={natural ? renderOverlay?.({ pageIndex: 0, width, height }) : null}
          >
            <img
              src={url}
              alt={t('preview.imageAlt', { name: file.name })}
              // Explicit width and height from the natural aspect ratio: never stretched.
              style={natural ? { width, height } : undefined}
              className="block max-w-none select-none"
              draggable={false}
              onLoad={(event) =>
                setNatural({
                  width: event.currentTarget.naturalWidth,
                  height: event.currentTarget.naturalHeight,
                })
              }
              onError={() => setFailed(true)}
            />
          </PageFrame>
        )
      }}
    </PreviewShell>
  )
}

// --- PDFs ---

function PdfPreview({
  file,
  renderOverlay,
  className,
  pageIndex,
  onPageChange,
  password: controlledPassword,
  onLocked,
  onOpened,
}: {
  file: File
  renderOverlay?: DocumentPreviewProps['renderOverlay']
  className: string
  password?: string | null
  onLocked?: DocumentPreviewProps['onPdfLocked']
  onOpened?: DocumentPreviewProps['onPdfOpened']
} & PageControl) {
  const { t } = useTranslation()
  // Not controlled (review page): the password typed into the preview itself, to view it only.
  const [ownPassword, setOwnPassword] = useState<string | null>(null)
  const controlled = onLocked !== undefined
  const password = controlled ? (controlledPassword ?? null) : ownPassword
  const state = usePdfDocument(file, password)

  // Tell the parent once per outcome (locked, wrong password, opened).
  const reported = useRef<string | null>(null)
  useEffect(() => {
    const outcome =
      state.status === 'ready'
        ? `ready:${password ?? ''}`
        : state.status === 'error' && state.reason.startsWith('password')
          ? state.reason
          : null
    if (!outcome || reported.current === outcome) return
    reported.current = outcome
    if (state.status === 'ready') onOpened?.(password)
    else if (
      state.status === 'error' &&
      (state.reason === 'password' || state.reason === 'password_incorrect')
    )
      onLocked?.(state.reason)
  }, [state, password, onLocked, onOpened])

  if (state.status === 'loading') {
    return (
      <PreviewMessage
        className={className}
        icon={<LoaderCircle className="text-muted size-6 animate-spin" />}
      >
        {t('preview.openingPdf')}
      </PreviewMessage>
    )
  }
  if (state.status === 'error') {
    if (!controlled && state.reason.startsWith('password')) {
      return (
        <PreviewMessage
          className={className}
          icon={<FileWarning className="text-butter-ink size-8" />}
        >
          <span className="text-ink font-bold">{t('preview.pdfErrors.password.title')}</span>
          <span className="max-w-sm">{t('pdfPassword.previewOnly')}</span>
          <span className="w-full max-w-sm">
            <PdfPasswordField
              fileName={file.name}
              privacyNote={false}
              problem={state.reason === 'password_incorrect' ? t('pdfPassword.incorrect') : null}
              onUnlock={setOwnPassword}
            />
          </span>
        </PreviewMessage>
      )
    }
    return (
      <PdfError
        reason={state.reason === 'password_incorrect' ? 'password' : state.reason}
        className={className}
      />
    )
  }
  return (
    <PdfPages
      doc={state.doc}
      renderOverlay={renderOverlay}
      className={className}
      pageIndex={pageIndex}
      onPageChange={onPageChange}
    />
  )
}

function PdfPages({
  doc,
  renderOverlay,
  className,
  pageIndex: controlledIndex,
  onPageChange,
}: {
  doc: PDFDocumentProxy
  renderOverlay?: DocumentPreviewProps['renderOverlay']
  className: string
} & PageControl) {
  const { t } = useTranslation()
  const [ownIndex, setOwnIndex] = useState(0)
  const [renderFailed, setRenderFailed] = useState(false)
  const count = doc.numPages
  const requested = controlledIndex ?? ownIndex
  // The result can have more pages than the file (e.g. a partial preview): never ask
  // PDF.js for a page that does not exist.
  const pageIndex = Math.min(Math.max(requested, 0), count - 1)
  const page = usePdfPage(doc, pageIndex)

  const changePage = (index: number) => {
    setRenderFailed(false)
    const next = Math.min(Math.max(index, 0), count - 1)
    if (onPageChange) onPageChange(next)
    else setOwnIndex(next)
  }

  return (
    <PreviewShell
      className={className}
      pages={count > 1 ? { index: pageIndex, count, onChange: changePage } : undefined}
    >
      {({ available, zoom }) => {
        if (requested >= count) {
          return <PageNotInPreview pageIndex={requested} pageCount={count} />
        }
        if (page === 'loading') {
          return <LoaderCircle className="text-muted m-auto size-6 animate-spin" />
        }
        if (page === 'error' || renderFailed) {
          return (
            <p className="text-body m-auto max-w-xs text-center text-sm">
              {t('preview.pageFailed', { page: pageIndex + 1 })}
            </p>
          )
        }
        const base = page.getViewport({ scale: 1 })
        const scale = fitScale(base, available) * zoom
        const width = base.width * scale
        const height = base.height * scale
        return (
          <PageFrame
            width={width}
            height={height}
            overlay={renderOverlay?.({ pageIndex, width, height })}
          >
            <PdfPageCanvas page={page} scale={scale} onRenderError={() => setRenderFailed(true)} />
          </PageFrame>
        )
      }}
    </PreviewShell>
  )
}

function PdfError({
  reason,
  className,
}: {
  reason: 'password' | 'damaged' | 'other'
  className: string
}) {
  const { t } = useTranslation()
  return (
    <PreviewMessage className={className} icon={<FileWarning className="text-butter-ink size-8" />}>
      <span className="text-ink font-bold">{t(`preview.pdfErrors.${reason}.title`)}</span>
      <span className="max-w-sm">{t(`preview.pdfErrors.${reason}.body`)}</span>
    </PreviewMessage>
  )
}

// --- Shared pieces ---

/** Shown when the OCR result has a page that the original file does not. */
function PageNotInPreview({ pageIndex, pageCount }: { pageIndex: number; pageCount: number }) {
  const { t } = useTranslation()
  return (
    <p className="text-body m-auto max-w-xs text-center text-sm">
      {t('preview.notInPreview', { count: pageCount, page: pageIndex + 1 })}
    </p>
  )
}

interface PreviewView {
  available: { width: number; height: number }
  /** Relative to the fit: 1 = fitted. */
  zoom: number
}

/** A point in the viewport (from its top-left corner) that should stay put while zooming. */
interface Anchor {
  x: number
  y: number
  ratio: number
}

/**
 * The toolbar plus the scrollable cream workspace, with everything that makes checking a page
 * comfortable:
 * - Zoom buttons that zoom around the centre of the view, and Fit page to see it all again.
 * - Ctrl (or ⌘) + scroll and trackpad pinch zoom around the cursor.
 * - Dragging with the mouse moves a zoomed page; a plain click still reaches the boxes.
 * - Keyboard, once the page has focus: + and − zoom, 0 fits again, the arrow keys scroll.
 * - Full screen, where the browser allows it.
 *
 * The workspace measures itself so pages can be fitted to it, and centres content smaller than
 * it (margin:auto keeps a zoomed-in page scrollable to every edge, unlike justify-content:center).
 */
function PreviewShell({
  className,
  pages,
  disabled,
  children,
}: {
  className: string
  pages?: { index: number; count: number; onChange: (index: number) => void }
  disabled?: boolean
  children: (view: PreviewView) => ReactNode
}) {
  const { t } = useTranslation()
  const [zoom, setZoom] = useState(1)
  const [sizeRef, size] = useElementSize<HTMLDivElement>()
  const [viewport, setViewport] = useState<HTMLDivElement | null>(null)
  const viewportRef = useCallback((node: HTMLDivElement | null) => {
    nodeRef.current = node
    setViewport(node)
  }, [])
  const nodeRef = useRef<HTMLDivElement | null>(null)
  const shellRef = useRef<HTMLDivElement>(null)
  const anchor = useRef<Anchor | null>(null)
  const [fullScreen, setFullScreen] = useState(false)
  const [canPan, setCanPan] = useState(false)
  const [panning, setPanning] = useState(false)
  const drag = useRef<{
    x: number
    y: number
    left: number
    top: number
    moved: boolean
    pointerId: number
  } | null>(null)
  const swallowClick = useRef(false)

  /** Zooms, keeping `pointer` (default: the centre of the view) in place. */
  const zoomBy = useCallback(
    (compute: (zoom: number) => number, pointer?: { x: number; y: number }) => {
      setZoom((prev) => {
        const next = clampZoom(compute(prev))
        if (next === prev) return prev
        const at =
          pointer ??
          (nodeRef.current
            ? { x: nodeRef.current.clientWidth / 2, y: nodeRef.current.clientHeight / 2 }
            : null)
        anchor.current = at ? { ...at, ratio: next / prev } : null
        return next
      })
    },
    [],
  )
  const fitPage = () => {
    anchor.current = null
    setZoom(1)
    nodeRef.current?.scrollTo({ left: 0, top: 0 })
  }

  // After a zoom has been drawn, scroll so the anchor point is where it was.
  useLayoutEffect(() => {
    const node = nodeRef.current
    const at = anchor.current
    if (!node || !at) return
    anchor.current = null
    node.scrollTo({
      left: anchoredScroll(node.scrollLeft, at.x, at.ratio),
      top: anchoredScroll(node.scrollTop, at.y, at.ratio),
    })
  }, [zoom])

  // Ctrl/⌘ + wheel and trackpad pinch (which browsers report as Ctrl + wheel). React's wheel
  // handler is passive, so the page would zoom too: listen natively to be able to stop that.
  useEffect(() => {
    if (!viewport || disabled) return
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) return
      event.preventDefault()
      const rect = viewport.getBoundingClientRect()
      zoomBy((zoom) => wheelZoom(zoom, event.deltaY), {
        x: event.clientX - rect.left,
        y: event.clientY - rect.top,
      })
    }
    viewport.addEventListener('wheel', onWheel, { passive: false })
    return () => viewport.removeEventListener('wheel', onWheel)
  }, [viewport, disabled, zoomBy])

  useEffect(() => {
    const onChange = () => setFullScreen(document.fullscreenElement === shellRef.current)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])
  const canFullScreen = typeof document !== 'undefined' && document.fullscreenEnabled === true
  const toggleFullScreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {})
    else void shellRef.current?.requestFullscreen().catch(() => {})
  }

  const available = {
    width: Math.max(size.width - PREVIEW_PADDING * 2, 0),
    height: Math.max(size.height - PREVIEW_PADDING * 2, 0),
  }

  return (
    <div ref={shellRef} className={`flex flex-col ${fullScreen ? 'bg-cream h-full' : ''}`}>
      <PreviewToolbar
        zoom={zoom}
        onZoomChange={(zoom) => zoomBy(() => zoom)}
        onFit={fitPage}
        pages={pages}
        fullScreen={canFullScreen ? { active: fullScreen, toggle: toggleFullScreen } : undefined}
        disabled={disabled}
      />
      {/* The frame is measured, not the scrolling area inside it: scrollbars appearing at high zoom
          would otherwise shrink the measured size, refit the page, remove the scrollbars and
          start again, making the page jump back and forth. */}
      <div ref={sizeRef} className={`relative ${fullScreen ? 'min-h-0 flex-1' : className}`}>
        <div
          ref={viewportRef}
          role="region"
          aria-label={t('preview.viewportLabel')}
          tabIndex={0}
          className={`bg-cream focus-visible:outline-bronze-strong absolute inset-0 flex overflow-auto p-4 focus-visible:outline-2 focus-visible:-outline-offset-2 ${
            panning ? 'cursor-grabbing select-none' : canPan ? 'cursor-grab' : ''
          }`}
          onKeyDown={(event) => {
            if (disabled || event.ctrlKey || event.metaKey || event.altKey) return
            if (event.key === '+' || event.key === '=') zoomBy((zoom) => nextZoom(zoom, 1))
            else if (event.key === '-' || event.key === '_') zoomBy((zoom) => nextZoom(zoom, -1))
            else if (event.key === '0') fitPage()
            else return
            event.preventDefault()
          }}
          onPointerDown={(event) => {
            if (event.pointerType !== 'mouse' || event.button !== 0) return
            if (!overflows(event.currentTarget)) return
            drag.current = {
              x: event.clientX,
              y: event.clientY,
              left: event.currentTarget.scrollLeft,
              top: event.currentTarget.scrollTop,
              moved: false,
              pointerId: event.pointerId,
            }
          }}
          onPointerMove={(event) => {
            const d = drag.current
            if (!d) {
              // Show the hand only when there is something to drag to.
              if (event.pointerType === 'mouse') {
                const next = overflows(event.currentTarget)
                if (next !== canPan) setCanPan(next)
              }
              return
            }
            const dx = event.clientX - d.x
            const dy = event.clientY - d.y
            if (!d.moved) {
              // A small wobble is still a click (selecting a box), not a drag.
              if (Math.hypot(dx, dy) < 4) return
              d.moved = true
              event.currentTarget.setPointerCapture(d.pointerId)
              setPanning(true)
            }
            event.currentTarget.scrollLeft = d.left - dx
            event.currentTarget.scrollTop = d.top - dy
          }}
          onPointerUp={(event) => endDrag(event.currentTarget)}
          onPointerCancel={(event) => endDrag(event.currentTarget)}
          onClickCapture={(event) => {
            // The click that ends a drag must not select a box.
            if (!swallowClick.current) return
            swallowClick.current = false
            event.preventDefault()
            event.stopPropagation()
          }}
        >
          {size.width > 0 && children({ available, zoom })}
        </div>
      </div>
    </div>
  )

  function endDrag(element: HTMLDivElement) {
    const d = drag.current
    drag.current = null
    if (!d?.moved) return
    if (element.hasPointerCapture(d.pointerId)) element.releasePointerCapture(d.pointerId)
    setPanning(false)
    swallowClick.current = true
    // If no click follows (released outside), do not swallow the next real one.
    window.setTimeout(() => (swallowClick.current = false))
  }
}

const PREVIEW_PADDING = 16

/** Whether the page is bigger than the view, so there is something to scroll or drag to. */
function overflows(element: HTMLElement): boolean {
  return (
    element.scrollWidth > element.clientWidth + 1 || element.scrollHeight > element.clientHeight + 1
  )
}

/** A page-sized box: the page itself plus an optional overlay positioned exactly on top. */
function PageFrame({
  width,
  height,
  hidden,
  overlay,
  children,
}: {
  width: number
  height: number
  hidden?: boolean
  overlay?: ReactNode
  children: ReactNode
}) {
  return (
    <div
      className={`border-line bg-surface shadow-soft-sm m-auto shrink-0 rounded-[6px] border ${hidden ? 'invisible absolute' : 'relative'}`}
      style={hidden ? undefined : { width, height }}
    >
      {children}
      {/* The layer ignores the mouse; boxes inside it opt in with pointer-events-auto. */}
      {overlay && <div className="pointer-events-none absolute inset-0">{overlay}</div>}
    </div>
  )
}

function PreviewUnavailable({ file, className }: { file: File; className: string }) {
  const { t } = useTranslation()
  const typeMessage = describeFileType(file.name)
  const type = translate(t, typeMessage)
  return (
    <PreviewMessage className={className} icon={<FileImage className="text-peach-ink size-8" />}>
      <span className="text-ink font-bold">{t('preview.unavailableTitle')}</span>
      <span className="max-w-sm">
        {typeMessage.key === 'fileTypes.tiff'
          ? t('preview.unavailableTiff')
          : t('preview.unavailableOther')}
      </span>
      <dl className="rounded-panel border-line bg-surface mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 border px-3 py-2 text-left text-xs">
        <dt className="text-muted">{t('preview.name')}</dt>
        <dd className="text-ink max-w-56 truncate font-semibold" title={file.name}>
          {file.name}
        </dd>
        <dt className="text-muted">{t('preview.type')}</dt>
        <dd className="text-ink font-semibold">{type}</dd>
        <dt className="text-muted">{t('preview.size')}</dt>
        <dd className="text-ink font-semibold">{formatBytes(file.size)}</dd>
      </dl>
    </PreviewMessage>
  )
}

function PreviewMessage({
  icon,
  children,
  className,
}: {
  icon: ReactNode
  children: ReactNode
  className: string
}) {
  return (
    <div
      className={`bg-cream text-body flex flex-col items-center justify-center gap-2 p-6 text-center text-sm ${className}`}
      role="status"
    >
      {icon}
      {children}
    </div>
  )
}
