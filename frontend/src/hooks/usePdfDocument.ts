import { useEffect, useState } from 'react'
import { documentOptions, loadPdfJs, type PDFDocumentProxy } from '../lib/pdf'
import { pdfFailure } from '../utils/pdfPassword'

export type PdfLoadState =
  | { status: 'loading' }
  | { status: 'ready'; doc: PDFDocumentProxy }
  | { status: 'error'; reason: 'password' | 'password_incorrect' | 'damaged' | 'other' }

/**
 * Opens a local PDF File with PDF.js. Only the document is opened here; pages are
 * rendered one at a time by PdfPageCanvas. The document is destroyed (freeing the
 * worker's memory) when the file changes or the component unmounts.
 *
 * Give the calling component a `key` per file so the state starts at 'loading' for each file.
 * `password` opens a password-protected PDF (it stays in memory, in PDF.js only).
 */
export function usePdfDocument(file: File, password?: string | null): PdfLoadState {
  const [state, setState] = useState<PdfLoadState>({ status: 'loading' })

  useEffect(() => {
    let cancelled = false
    let destroy: (() => void) | null = null

    async function open() {
      try {
        const pdfjs = await loadPdfJs()
        const data = new Uint8Array(await file.arrayBuffer())
        if (cancelled) return
        // The bytes come from memory: nothing is fetched over the network.
        const task = pdfjs.getDocument(documentOptions(data, password))
        destroy = () => void task.destroy()
        const doc = await task.promise
        if (!cancelled) setState({ status: 'ready', doc })
      } catch (error) {
        if (cancelled) return
        setState({ status: 'error', reason: pdfFailure(error) })
      }
    }

    void open()
    return () => {
      cancelled = true
      destroy?.()
    }
  }, [file, password])

  return state
}
