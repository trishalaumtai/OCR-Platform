import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * Developer view of the raw OCR data, collapsed by default and shown only with "Technical
 * details" on. It is secondary to the readable views: useful for checking exactly what the OCR
 * service returned, or for handing the data to another system.
 */
export function RawJsonPanel({ label, data }: { label: string; data: unknown }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)
  const json = JSON.stringify(data, null, 2)

  async function copy() {
    try {
      await navigator.clipboard.writeText(json)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false) // clipboard blocked; the text can still be selected
    }
  }

  return (
    <details className="group border-t border-stone-100">
      <summary className="flex cursor-pointer items-center justify-between gap-2 px-4 py-2.5 text-sm font-semibold text-stone-700 select-none">
        {label}
        <span className="text-xs font-normal text-stone-500 group-open:hidden">
          {t('common.show')}
        </span>
      </summary>
      <div className="px-4 pb-4">
        <div className="mb-2 flex justify-end">
          <button
            type="button"
            onClick={copy}
            className="border-brand-200 text-brand-700 hover:bg-brand-50 inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold"
          >
            {copied ? (
              <Check className="size-3.5 text-emerald-600" />
            ) : (
              <Copy className="size-3.5" />
            )}
            {copied ? t('common.copied') : t('review.copyJson')}
          </button>
        </div>
        <pre className="max-h-96 overflow-auto rounded-xl bg-stone-50 p-3 font-mono text-[11px] leading-relaxed text-stone-700">
          {json}
        </pre>
      </div>
    </details>
  )
}
