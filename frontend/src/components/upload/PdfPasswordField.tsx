import { LockKeyhole, LoaderCircle } from 'lucide-react'
import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { MAX_PDF_PASSWORD_CHARS } from '../../utils/pdfPassword'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

interface PdfPasswordFieldProps {
  /** The file it is for (named in the label, so several fields on one page stay distinct). */
  fileName: string
  /** Shown as an alert under the field. */
  problem: string | null
  onUnlock: (password: string) => void
  busy?: boolean
  disabled?: boolean
  /** "Unlock" (default) or e.g. "Unlock and upload". */
  submitLabel?: string
  /** The note on how the password is used (not needed for a preview-only unlock). */
  privacyNote?: boolean
}

/**
 * The password of a protected PDF: a labelled password box (never autofilled or remembered by
 * this page) and an Unlock button. The typed text stays in this component until submitted.
 */
export function PdfPasswordField({
  fileName,
  problem,
  onUnlock,
  busy = false,
  disabled = false,
  submitLabel,
  privacyNote = true,
}: PdfPasswordFieldProps) {
  const { t } = useTranslation()
  const id = useId()
  const [value, setValue] = useState('')

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!value || busy || disabled) return
    onUnlock(value)
    setValue('')
  }

  return (
    <form
      onSubmit={submit}
      className="space-y-2 rounded-2xl border border-orange-200 bg-orange-50/60 p-3 text-left"
      data-testid="pdf-password"
    >
      <label
        htmlFor={`${id}-password`}
        className="flex items-center gap-1.5 text-sm font-semibold text-stone-800"
      >
        <LockKeyhole className="size-4 shrink-0 text-orange-700" aria-hidden />
        <span className="min-w-0 break-words">{t('pdfPassword.label', { name: fileName })}</span>
      </label>
      <div className="flex min-w-0 flex-wrap gap-2">
        <input
          id={`${id}-password`}
          type="password"
          autoComplete="off"
          value={value}
          maxLength={MAX_PDF_PASSWORD_CHARS}
          disabled={disabled}
          aria-invalid={problem !== null}
          aria-describedby={
            [problem ? `${id}-problem` : '', privacyNote ? `${id}-note` : '']
              .filter(Boolean)
              .join(' ') || undefined
          }
          onChange={(e) => setValue(e.target.value)}
          className="focus:border-brand-400 focus:ring-brand-200 block min-w-0 flex-1 basis-40 rounded-full border border-stone-300 bg-white px-3 py-1.5 text-sm outline-none focus:ring-2 disabled:bg-stone-50"
        />
        <button
          type="submit"
          disabled={!value || busy || disabled}
          aria-busy={busy}
          className={`${SECONDARY_BUTTON} shrink-0`}
        >
          {busy && <LoaderCircle className="size-4 animate-spin" aria-hidden />}
          {submitLabel ?? t('pdfPassword.unlock')}
        </button>
      </div>
      {problem && (
        <p id={`${id}-problem`} className="text-xs font-medium text-red-700" role="alert">
          {problem}
        </p>
      )}
      {privacyNote && (
        <p id={`${id}-note`} className="text-xs text-stone-600">
          {t('pdfPassword.privacy')}
        </p>
      )}
    </form>
  )
}
