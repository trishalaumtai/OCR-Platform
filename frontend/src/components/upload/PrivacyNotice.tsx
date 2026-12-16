import { ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

/** Short privacy notice next to the upload area, with a link to the full privacy page. */
export function PrivacyNotice({ retentionHours }: { retentionHours: number }) {
  const { t } = useTranslation()
  return (
    <aside
      className="rounded-panel border-sage-mid/40 bg-wash-sage text-body flex items-start gap-2.5 border px-4 py-3 text-xs leading-relaxed"
      aria-label={t('privacy.title')}
      data-testid="privacy-notice"
    >
      <span className="bg-surface text-sage-ink ring-sage-mid/40 mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-[8px] ring-1">
        <ShieldCheck className="size-3.5" aria-hidden />
      </span>
      <p>
        {t('privacy.notice', { hours: retentionHours })}{' '}
        <Link
          to="/privacy"
          className="text-sage-ink hover:text-ink font-semibold underline underline-offset-2"
        >
          {t('privacy.link')}
        </Link>
      </p>
    </aside>
  )
}
