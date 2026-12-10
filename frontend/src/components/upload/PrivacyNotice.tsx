import { ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

/** Short privacy notice next to the upload area, with a link to the full privacy page. */
export function PrivacyNotice({ retentionHours }: { retentionHours: number }) {
  const { t } = useTranslation()
  return (
    <aside
      className="flex items-start gap-2.5 rounded-xl border border-stone-200 bg-white/70 px-4 py-3 text-xs leading-relaxed text-stone-700"
      aria-label={t('privacy.title')}
      data-testid="privacy-notice"
    >
      <ShieldCheck className="text-brand-700 mt-0.5 size-4 shrink-0" aria-hidden />
      <p>
        {t('privacy.notice', { hours: retentionHours })}{' '}
        <Link
          to="/privacy"
          className="text-brand-800 font-semibold underline underline-offset-2 hover:text-stone-900"
        >
          {t('privacy.link')}
        </Link>
      </p>
    </aside>
  )
}
