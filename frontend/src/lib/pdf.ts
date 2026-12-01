/**
 * Lazy loader for PDF.js, the library that draws PDF pages in the browser.
 *
 * PDF.js is large (~1 MB), so it is downloaded only the first time a PDF is previewed;
 * image-only users never pay for it. Its worker (the part that parses the PDF in a
 * background thread) is bundled by Vite from node_modules via the `?url` import:
 * no CDN, so previews work offline and the version always matches the library.
 */
import type * as PdfJs from 'pdfjs-dist'

export type { PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist'

let loading: Promise<typeof PdfJs> | null = null

export function loadPdfJs(): Promise<typeof PdfJs> {
  loading ??= Promise.all([
    import('pdfjs-dist'),
    import('pdfjs-dist/build/pdf.worker.min.mjs?url'),
  ]).then(([pdfjs, worker]) => {
    pdfjs.GlobalWorkerOptions.workerSrc = worker.default
    return pdfjs
  })
  // If the download failed (e.g. offline), allow a later attempt instead of caching the failure.
  loading.catch(() => {
    loading = null
  })
  return loading
}
