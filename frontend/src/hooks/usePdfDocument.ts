import { useEffect, useState } from 'react'
import { loadPdfJs, type PDFDocumentProxy } from '../lib/pdf'

export type PdfLoadState =
  | { status: 'loading' }
  | { status: 'ready'; doc: PDFDocumentProxy }
  | { status: 'error'; reason: 'password' | 'damaged' | 'other' }

/**
 * Opens a local PDF File with PDF.js. Only the document is opened here; pages are
 * rendered one at a time by PdfPageCanvas. The document is destroyed (freeing the
 * worker's memory) when the file changes or the component unmounts.
 *
 * Give the calling component a `key` per file so the state starts at 'loading' for each file.
 */
export function usePdfDocument(file: File): PdfLoadState {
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
        const task = pdfjs.getDocument({ data })
        destroy = () => void task.destroy()
        const doc = await task.promise
        if (!cancelled) setState({ status: 'ready', doc })
      } catch (error) {
        if (cancelled) return
        const name = (error as { name?: string } | null)?.name
        setState({
          status: 'error',
          reason:
            name === 'PasswordException'
              ? 'password'
              : name === 'InvalidPDFException'
                ? 'damaged'
                : 'other',
        })
      }
    }

    void open()
    return () => {
      cancelled = true
      destroy?.()
    }
  }, [file])

  return state
}
