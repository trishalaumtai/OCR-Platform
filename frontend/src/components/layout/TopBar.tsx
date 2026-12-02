import { FlaskConical, RefreshCw, Server } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { BackendStatus } from '../../hooks/useBackendHealth'
import { errorText } from '../../i18n/i18n'
import { StatusDot } from '../common/StatusDot'
import { LanguageSwitch } from './LanguageSwitch'

interface TopBarProps {
  status: BackendStatus
  onRetry: () => void
}

export function TopBar({ status, onRetry }: TopBarProps) {
  const { t, i18n } = useTranslation()
  return (
    <header className="flex h-16 shrink-0 items-center justify-end gap-2 border-b border-stone-200/70 bg-white/80 px-3 backdrop-blur sm:gap-3 sm:px-6">
      {status.state === 'online' && <IntegrationModeBadge status={status} />}

      <div
        className="flex items-center gap-2 rounded-full border border-stone-200 bg-white px-3 py-1.5 text-sm font-medium"
        title={status.state === 'offline' ? errorText(t, i18n.language, status) : undefined}
        role="status"
      >
        <Server className="size-4 text-stone-500" aria-hidden />
        {status.state === 'checking' && (
          <>
            <StatusDot tone="neutral" /> {t('status.connecting')}
          </>
        )}
        {status.state === 'online' && (
          <>
            <StatusDot tone="success" />{' '}
            <span className="hidden sm:inline">{t('status.online')}</span>
            <span className="sm:hidden">{t('status.onlineShort')}</span>
          </>
        )}
        {status.state === 'offline' && (
          <>
            <StatusDot tone="danger" />{' '}
            <span className="hidden sm:inline">{t('status.offline')}</span>
            <span className="sm:hidden">{t('status.offlineShort')}</span>
            <button
              type="button"
              onClick={onRetry}
              className="ml-1 rounded p-0.5 text-stone-500 hover:bg-stone-100 hover:text-stone-800"
              aria-label={t('status.retry')}
            >
              <RefreshCw className="size-3.5" />
            </button>
          </>
        )}
      </div>
      <LanguageSwitch />
    </header>
  )
}

function IntegrationModeBadge({ status }: { status: Extract<BackendStatus, { state: 'online' }> }) {
  const { t } = useTranslation()
  const { ocr_mode, live_service_configured } = status.health
  if (ocr_mode === 'mock') {
    return (
      <span
        className="flex items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-3 py-1.5 text-sm font-semibold whitespace-nowrap text-violet-800"
        title={t('status.mockTitle')}
      >
        <FlaskConical className="size-4" aria-hidden />
        <span className="sm:hidden">{t('status.mockShort')}</span>
        <span className="hidden sm:inline">{t('status.mockLong')}</span>
      </span>
    )
  }
  return (
    <span
      className={`flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm font-semibold ${
        live_service_configured
          ? 'border-brand-200 bg-brand-50 text-brand-800'
          : 'border-red-200 bg-red-50 text-red-800'
      }`}
    >
      {live_service_configured ? t('status.live') : t('status.liveNotConfigured')}
    </span>
  )
}
