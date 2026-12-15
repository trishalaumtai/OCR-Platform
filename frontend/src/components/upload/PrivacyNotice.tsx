import { ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

/** Short privacy notice next to the upload area, with a link to the full privacy page. */
export function PrivacyNotice({ retentionHours }: { retentionHours: number }) {
  const { t } = useTranslation()
  return (
    <aside
      className="flex items-start gap-2.5 rounded-panel border border-line bg-cream/70 px-4 py-3 text-xs leading-relaxed text-body"
      aria-label={t('privacy.title')}
      data-testid="privacy-notice"
    >
      <ShieldCheck className="mt-0.5 size-4 shrink-0 text-bronze" aria-hidden />
      <p>
        {t('privacy.notice', { hours: retentionHours })}{' '}
        <Link
          to="/privacy"
          className="font-semibold text-bronze underline underline-offset-2 hover:text-ink"
        >
          {t('privacy.link')}
        </Link>
      </p>
    </aside>
  )
}
