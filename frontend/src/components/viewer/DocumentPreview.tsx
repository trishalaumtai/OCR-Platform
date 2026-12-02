import { FileImage, FileWarning, LoaderCircle } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useElementSize } from '../../hooks/useElementSize'
import { useObjectUrl } from '../../hooks/useObjectUrl'
import { usePdfDocument } from '../../hooks/usePdfDocument'
import { usePdfPage } from '../../hooks/usePdfPage'
import type { PDFDocumentProxy } from '../../lib/pdf'
import { fileId } from '../../utils/fileIdentity'
import { describeFileType, previewKind } from '../../utils/fileValidation'
import { formatBytes } from '../../utils/format'
import { fitScale } from '../../utils/zoom'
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
}: DocumentPreviewProps) {
  if (!file) {
    return (
      <PreviewMessage className={className} icon={<FileImage className="size-8 text-stone-300" />}>
        Select a document to see a preview.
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
          // An image is one page; the result may have more (always possible in mock mode).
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
                alt={`Preview of ${file.name}`}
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
}: {
  file: File
  renderOverlay?: DocumentPreviewProps['renderOverlay']
  className: string
} & PageControl) {
  const state = usePdfDocument(file)

  if (state.status === 'loading') {
    return (
      <PreviewMessage
        className={className}
        icon={<LoaderCircle className="size-6 animate-spin text-stone-400" />}
      >
        Opening PDF…
      </PreviewMessage>
    )
  }
  if (state.status === 'error') {
    return <PdfError reason={state.reason} className={className} />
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
  const [ownIndex, setOwnIndex] = useState(0)
  const [zoom, setZoom] = useState(1)
  const [renderFailed, setRenderFailed] = useState(false)
  const count = doc.numPages
  const requested = controlledIndex ?? ownIndex
  // The result can have more pages than the file (mock data, or a partial preview): never ask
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
            return <LoaderCircle className="m-auto size-6 animate-spin text-stone-400" />
          }
          if (page === 'error' || renderFailed) {
            return (
              <p className="m-auto max-w-xs text-center text-sm text-stone-600">
                Page {pageIndex + 1} could not be displayed. The rest of the document may still
                preview, and the file can still be processed.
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

const PDF_ERRORS = {
  password: {
    title: 'This PDF is password-protected',
    body: 'It cannot be previewed, and the OCR service will most likely not be able to read it either. Remove the password (for example by printing it to a new PDF) and select it again.',
  },
  damaged: {
    title: 'The document could not be opened',
    body: 'The PDF appears to be damaged or incomplete. You can still try processing it; the server will check it again.',
  },
  other: {
    title: 'Preview not available',
    body: 'This PDF could not be previewed in the browser. You can still try processing it.',
  },
} as const

function PdfError({ reason, className }: { reason: keyof typeof PDF_ERRORS; className: string }) {
  const { title, body } = PDF_ERRORS[reason]
  return (
    <PreviewMessage className={className} icon={<FileWarning className="size-8 text-orange-500" />}>
      <span className="font-medium text-stone-800">{title}</span>
      <span className="max-w-sm">{body}</span>
    </PreviewMessage>
  )
}

// --- Shared pieces ---

/** Shown when the OCR result has a page that the original file does not. */
function PageNotInPreview({ pageIndex, pageCount }: { pageIndex: number; pageCount: number }) {
  return (
    <p className="m-auto max-w-xs text-center text-sm text-stone-600">
      The original file has {pageCount === 1 ? 'only one page' : `${pageCount} pages`}, so page{' '}
      {pageIndex + 1} of the result has no preview. In mock mode this is expected: the result is
      sample data, not a reading of this file.
    </p>
  )
}

/**
 * The scrollable grey workspace. Measures its own size so pages can be fitted to it,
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
    <div ref={ref} className={`relative flex overflow-auto bg-stone-100 p-4 ${className}`}>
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
      className={`m-auto shrink-0 border border-stone-200 bg-white shadow-sm ${hidden ? 'invisible absolute' : 'relative'}`}
      style={hidden ? undefined : { width, height }}
    >
      {children}
      {/* The layer ignores the mouse; boxes inside it opt in with pointer-events-auto. */}
      {overlay && <div className="pointer-events-none absolute inset-0">{overlay}</div>}
    </div>
  )
}

function PreviewUnavailable({ file, className }: { file: File; className: string }) {
  const type = describeFileType(file.name)
  return (
    <PreviewMessage className={className} icon={<FileImage className="size-8 text-stone-300" />}>
      <span className="font-medium text-stone-800">Preview not available in this browser</span>
      <span className="max-w-sm">
        This browser cannot display {type.startsWith('TIFF') ? 'TIFF images' : 'this file'}, but it
        can still be processed.
      </span>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded-xl border border-stone-200 bg-white px-3 py-2 text-left text-xs">
        <dt className="text-stone-500">Name</dt>
        <dd className="max-w-56 truncate text-stone-800" title={file.name}>
          {file.name}
        </dd>
        <dt className="text-stone-500">Type</dt>
        <dd className="text-stone-800">{type}</dd>
        <dt className="text-stone-500">Size</dt>
        <dd className="text-stone-800">{formatBytes(file.size)}</dd>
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
      className={`flex flex-col items-center justify-center gap-2 bg-stone-50 p-6 text-center text-sm text-stone-500 ${className}`}
      role="status"
    >
      {icon}
      {children}
    </div>
  )
}
