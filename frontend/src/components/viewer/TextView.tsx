import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { OcrResult } from '../../types/ocr'
import { documentToPlainText } from '../../utils/resultText'

/** The whole document as plain text (with the reviewer's corrections), ready to copy. */
export function TextView({
  result,
  correctionCount = 0,
}: {
  result: OcrResult
  correctionCount?: number
}) {
  const { t } = useTranslation()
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
    return <p className="p-6 text-center text-sm text-stone-500">{t('textView.empty')}</p>
  }

  return (
    <div className="card">
      <div className="flex items-center justify-end gap-3 border-b border-stone-200 px-3 py-2">
        {correctionCount > 0 && (
          <span className="mr-auto text-xs text-stone-500">
            {t('textView.includes', { count: correctionCount })}
          </span>
        )}
        <button
          type="button"
          onClick={copy}
          className="border-brand-200 text-brand-700 hover:bg-brand-50 inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1 text-sm font-semibold"
        >
          {copied ? <Check className="size-4 text-emerald-600" /> : <Copy className="size-4" />}
          {copied ? t('common.copied') : t('textView.copy')}
        </button>
      </div>
      <pre className="max-h-[70vh] overflow-auto p-4 font-sans text-sm whitespace-pre-wrap text-stone-800">
        {text}
      </pre>
    </div>
  )
}
