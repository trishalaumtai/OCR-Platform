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
      className="rounded-panel border-butter-mid/40 bg-wash-butter space-y-2 border p-3.5 text-left"
      data-testid="pdf-password"
    >
      <label
        htmlFor={`${id}-password`}
        className="text-ink flex items-center gap-1.5 text-sm font-bold"
      >
        <LockKeyhole className="text-butter-ink size-4 shrink-0" aria-hidden />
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
          className="rounded-input border-line bg-surface text-ink placeholder:text-muted focus:border-amber focus:ring-amber/20 disabled:bg-cream disabled:text-muted block min-w-0 flex-1 basis-40 border px-3.5 py-2 text-sm outline-none focus:ring-2"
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
        <p id={`${id}-problem`} className="text-rose-ink text-xs font-bold" role="alert">
          {problem}
        </p>
      )}
      {privacyNote && (
        <p id={`${id}-note`} className="text-body text-xs">
          {t('pdfPassword.privacy')}
        </p>
      )}
    </form>
  )
}
