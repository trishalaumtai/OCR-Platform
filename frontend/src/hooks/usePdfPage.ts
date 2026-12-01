import { useEffect, useState } from 'react'
import type { PDFDocumentProxy, PDFPageProxy } from '../lib/pdf'

type PageState =
  { index: number; status: 'ready'; page: PDFPageProxy } | { index: number; status: 'error' }

/**
 * Loads one page of an open PDF. Only the page being viewed is loaded, so a
 * 300-page PDF costs no more to preview than a 1-page one.
 */
export function usePdfPage(
  doc: PDFDocumentProxy,
  pageIndex: number,
): PDFPageProxy | 'loading' | 'error' {
  const [state, setState] = useState<PageState | null>(null)

  useEffect(() => {
    let cancelled = false
    let loaded: PDFPageProxy | null = null
    doc.getPage(pageIndex + 1).then(
      (page) => {
        loaded = page
        if (!cancelled) setState({ index: pageIndex, status: 'ready', page })
      },
      () => {
        if (!cancelled) setState({ index: pageIndex, status: 'error' })
      },
    )
    return () => {
      cancelled = true
      loaded?.cleanup()
    }
  }, [doc, pageIndex])

  // Derived during render, so a page from a previous index is never shown.
  if (!state || state.index !== pageIndex) return 'loading'
  return state.status === 'ready' ? state.page : 'error'
}
