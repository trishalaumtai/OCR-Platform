import { RefreshCw } from 'lucide-react'
import { useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { isNewVersion, subscribeNewVersion } from '../../utils/newVersion'

/**
 * Shown when the platform was updated while this tab was open and part of the page could not be
 * loaded (finding R2.1). Reloading fetches the new version; saved work is on the server.
 */
export function NewVersionBanner() {
  const { t } = useTranslation()
  const stale = useSyncExternalStore(subscribeNewVersion, isNewVersion)
  if (!stale) return null
  return (
    <div
      role="alert"
      data-testid="new-version"
      className="rounded-panel border-butter-mid/50 bg-wash-butter text-butter-ink shadow-soft fixed inset-x-4 bottom-4 z-50 mx-auto flex max-w-xl flex-wrap items-center gap-3 border px-4 py-3 text-sm"
    >
      <p className="min-w-0 flex-1">
        <span className="font-bold">{t('newVersion.title')}</span> {t('newVersion.body')}
      </p>
      <button
        type="button"
        onClick={() => window.location.reload()}
        className="bg-amber text-on-amber focus-visible:outline-bronze-strong inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-bold focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        <RefreshCw className="size-3.5" aria-hidden />
        {t('newVersion.reload')}
      </button>
    </div>
  )
}
