import { ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

/** Short privacy notice next to the upload area, with a link to the full privacy page. */
export function PrivacyNotice({ retentionHours }: { retentionHours: number }) {
  const { t } = useTranslation()
  return (
    <aside
      className="flex items-start gap-2.5 rounded-panel border border-sage-mid/50 bg-linear-to-r from-pastel-mint/70 via-pastel-sage/50 to-pastel-sky/30 px-4 py-3 text-xs leading-relaxed text-body"
      aria-label={t('privacy.title')}
      data-testid="privacy-notice"
    >
      <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-[8px] bg-surface/80 text-sage-ink ring-1 ring-sage-mid/50">
        <ShieldCheck className="size-3.5" aria-hidden />
      </span>
      <p>
        {t('privacy.notice', { hours: retentionHours })}{' '}
        <Link
          to="/privacy"
          className="font-semibold text-sage-ink underline underline-offset-2 hover:text-ink"
        >
          {t('privacy.link')}
        </Link>
      </p>
    </aside>
  )
}
