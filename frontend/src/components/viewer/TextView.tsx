import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import type { OcrResult } from '../../types/ocr'
import { documentToPlainText } from '../../utils/resultText'

/** The whole document as plain text, ready to copy. */
export function TextView({ result }: { result: OcrResult }) {
  const text = documentToPlainText(result)
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false) // clipboard blocked (e.g. insecure context); the text can still be selected
    }
  }

  if (!text) {
    return (
      <p className="p-6 text-center text-sm text-slate-500">No text was found in this document.</p>
    )
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-xs">
      <div className="flex justify-end border-b border-slate-200 px-3 py-2">
        <button
          type="button"
          onClick={copy}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 px-2.5 py-1 text-sm hover:bg-slate-50"
        >
          {copied ? <Check className="size-4 text-emerald-600" /> : <Copy className="size-4" />}
          {copied ? 'Copied' : 'Copy text'}
        </button>
      </div>
      <pre className="max-h-[70vh] overflow-auto p-4 font-sans text-sm whitespace-pre-wrap text-slate-800">
        {text}
      </pre>
    </div>
  )
}
