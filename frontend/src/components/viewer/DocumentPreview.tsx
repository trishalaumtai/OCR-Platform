import { FileImage, FileWarning, LoaderCircle } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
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
import { fitScale } from '../../utils/zoom'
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
      <PreviewMessage
        className={className}
        icon={<FileImage className="size-8 text-peach-ink" />}
      >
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
  const [zoom, setZoom] = useState(1)

  if (failed) return <PreviewUnavailable file={file} className={className} />

  return (
    <div className="flex flex-col">
      <PreviewToolbar zoom={zoom} onZoomChange={setZoom} disabled={!natural} />
      <PreviewViewport className={className}>
        {(available) => {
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
      </PreviewViewport>
    </div>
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
        icon={<LoaderCircle className="size-6 animate-spin text-muted" />}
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
          icon={<FileWarning className="size-8 text-butter-ink" />}
        >
          <span className="font-bold text-ink">{t('preview.pdfErrors.password.title')}</span>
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
  const [zoom, setZoom] = useState(1)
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
    <div className="flex flex-col">
      <PreviewToolbar
        zoom={zoom}
        onZoomChange={setZoom}
        pages={count > 1 ? { index: pageIndex, count, onChange: changePage } : undefined}
      />
      <PreviewViewport className={className}>
        {(available) => {
          if (requested >= count) {
            return <PageNotInPreview pageIndex={requested} pageCount={count} />
          }
          if (page === 'loading') {
            return <LoaderCircle className="m-auto size-6 animate-spin text-muted" />
          }
          if (page === 'error' || renderFailed) {
            return (
              <p className="m-auto max-w-xs text-center text-sm text-body">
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
              <PdfPageCanvas
                page={page}
                scale={scale}
                onRenderError={() => setRenderFailed(true)}
              />
            </PageFrame>
          )
        }}
      </PreviewViewport>
    </div>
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
    <PreviewMessage className={className} icon={<FileWarning className="size-8 text-butter-ink" />}>
      <span className="font-bold text-ink">{t(`preview.pdfErrors.${reason}.title`)}</span>
      <span className="max-w-sm">{t(`preview.pdfErrors.${reason}.body`)}</span>
    </PreviewMessage>
  )
}

// --- Shared pieces ---

/** Shown when the OCR result has a page that the original file does not. */
function PageNotInPreview({ pageIndex, pageCount }: { pageIndex: number; pageCount: number }) {
  const { t } = useTranslation()
  return (
    <p className="m-auto max-w-xs text-center text-sm text-body">
      {t('preview.notInPreview', { count: pageCount, page: pageIndex + 1 })}
    </p>
  )
}

/**
 * The scrollable cream workspace. Measures its own size so pages can be fitted to it,
 * and centres content that is smaller than the viewport (margin:auto keeps a zoomed-in
 * page scrollable to every edge, unlike justify-content:center).
 */
function PreviewViewport({
  className,
  children,
}: {
  className: string
  children: (available: { width: number; height: number }) => ReactNode
}) {
  const [ref, size] = useElementSize<HTMLDivElement>()
  const PADDING = 16
  const available = {
    width: Math.max(size.width - PADDING * 2, 0),
    height: Math.max(size.height - PADDING * 2, 0),
  }
  return (
    <div ref={ref} className={`relative flex overflow-auto bg-linear-to-br from-cream via-cream to-pastel-sky/25 p-4 ${className}`}>
      {size.width > 0 && children(available)}
    </div>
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
      className={`m-auto shrink-0 rounded-[6px] border border-line bg-surface shadow-soft-sm ${hidden ? 'invisible absolute' : 'relative'}`}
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
    <PreviewMessage
      className={className}
      icon={<FileImage className="size-8 text-peach-ink" />}
    >
      <span className="font-bold text-ink">{t('preview.unavailableTitle')}</span>
      <span className="max-w-sm">
        {typeMessage.key === 'fileTypes.tiff'
          ? t('preview.unavailableTiff')
          : t('preview.unavailableOther')}
      </span>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded-panel border border-line bg-surface px-3 py-2 text-left text-xs">
        <dt className="text-muted">{t('preview.name')}</dt>
        <dd className="max-w-56 truncate font-semibold text-ink" title={file.name}>
          {file.name}
        </dd>
        <dt className="text-muted">{t('preview.type')}</dt>
        <dd className="font-semibold text-ink">{type}</dd>
        <dt className="text-muted">{t('preview.size')}</dt>
        <dd className="font-semibold text-ink">{formatBytes(file.size)}</dd>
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
      className={`flex flex-col items-center justify-center gap-2 bg-linear-to-b from-cream/70 to-pastel-sky/20 p-6 text-center text-sm text-body ${className}`}
      role="status"
    >
      {icon}
      {children}
    </div>
  )
}
