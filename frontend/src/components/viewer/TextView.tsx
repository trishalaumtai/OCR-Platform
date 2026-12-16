import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { OcrResult } from '../../types/ocr'
import { documentToPlainText } from '../../utils/resultText'
import { copyText } from '../../utils/copyText'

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
    const ok = await copyText(text)
    setCopied(ok)
    if (ok) window.setTimeout(() => setCopied(false), 2000)
  }

  if (!text) {
    return <p className="text-body p-6 text-center text-sm">{t('textView.empty')}</p>
  }

  return (
    <div className="card">
      <div className="border-line flex items-center justify-end gap-3 border-b px-3 py-2.5">
        {correctionCount > 0 && (
          <span className="text-body mr-auto text-xs">
            {t('textView.includes', { count: correctionCount })}
          </span>
        )}
        <button
          type="button"
          onClick={copy}
          className="border-line bg-surface text-bronze shadow-soft-sm hover:border-gold/50 hover:bg-cream inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-sm font-bold transition"
        >
          {copied ? <Check className="text-sage-ink size-4" /> : <Copy className="size-4" />}
          {copied ? t('common.copied') : t('textView.copy')}
        </button>
      </div>
      <pre className="text-body max-h-[70vh] overflow-auto p-5 font-sans text-sm leading-relaxed whitespace-pre-wrap">
        {text}
      </pre>
    </div>
  )
}
