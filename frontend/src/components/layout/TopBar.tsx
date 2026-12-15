import {
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  Server,
  TriangleAlert,
  UserRound,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useAuth } from '../../context/authContext'
import { formatTime } from '../../utils/format'
import type { BackendStatus } from '../../hooks/useBackendHealth'
import { errorText } from '../../i18n/i18n'
import { StatusDot } from '../common/StatusDot'
import { LanguageSwitch } from './LanguageSwitch'

interface TopBarProps {
  status: BackendStatus
  onRetry: () => void
  /** The sidebar's open/close button. Omitted = no button. */
  sidebar?: { open: boolean; onToggle: () => void; controls: string }
}

export function TopBar({ status, onRetry, sidebar }: TopBarProps) {
  const { t, i18n } = useTranslation()
  return (
    <header className="flex h-16 shrink-0 items-center justify-end gap-2 border-b border-line bg-paper/85 px-3 backdrop-blur sm:gap-3 sm:px-6">
      {sidebar && (
        <button
          type="button"
          onClick={sidebar.onToggle}
          aria-expanded={sidebar.open}
          aria-controls={sidebar.controls}
          aria-label={sidebar.open ? t('shell.sidebar.hide') : t('shell.sidebar.show')}
          title={sidebar.open ? t('shell.sidebar.hide') : t('shell.sidebar.show')}
          className="mr-auto rounded-full p-2 text-body transition hover:bg-pastel-sand hover:text-ink"
        >
          {sidebar.open ? (
            <PanelLeftClose className="size-5" aria-hidden />
          ) : (
            <PanelLeftOpen className="size-5" aria-hidden />
          )}
        </button>
      )}
      {status.state === 'online' && <OcrServiceBadge status={status} />}

      <div
        className="flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1.5 text-sm font-medium text-body shadow-soft-sm"
        title={status.state === 'offline' ? errorText(t, i18n.language, status) : undefined}
        role="status"
      >
        <Server className="size-4 text-muted" aria-hidden />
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
              className="ml-1 rounded-full p-0.5 text-muted hover:bg-cream hover:text-ink"
              aria-label={t('status.retry')}
            >
              <RefreshCw className="size-3.5" />
            </button>
          </>
        )}
      </div>
      <UsageChip />
      <LanguageSwitch />
      <AccountMenu />
    </header>
  )
}

/** Today's pages, e.g. "23 / 100 pages today"; the tooltip says when the allowance resets. */
function UsageChip() {
  const { usage } = useAuth()
  const { t, i18n } = useTranslation()
  if (!usage) return null
  const low = usage.pages_remaining <= Math.max(1, Math.floor(usage.daily_page_limit * 0.1))
  return (
    <span
      className={`hidden items-center rounded-full border px-3 py-1.5 text-sm font-semibold whitespace-nowrap md:flex ${
        low
          ? 'border-[#ecdfb6] bg-pastel-butter text-butter-ink'
          : 'border-line bg-surface text-body'
      }`}
      title={t('usage.resetsAt', { time: formatTime(usage.resets_at, i18n.language) })}
    >
      {t('usage.chip', { used: usage.pages_used, limit: usage.daily_page_limit })}
    </span>
  )
}

function AccountMenu() {
  const { user, signOut } = useAuth()
  const { t } = useTranslation()
  if (!user) return null
  return (
    <div className="flex items-center gap-1 rounded-full border border-line bg-surface py-1 pr-1 pl-3 text-sm font-medium shadow-soft-sm">
      <UserRound className="size-4 text-muted" aria-hidden />
      <span className="hidden max-w-32 truncate lg:inline">{user.username}</span>
      <button
        type="button"
        onClick={() => void signOut()}
        className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap text-body hover:bg-pastel-sand hover:text-ink"
        title={t('auth.signOutTitle', { name: user.username })}
      >
        <LogOut className="size-3.5" aria-hidden /> {t('auth.signOut')}
      </button>
    </div>
  )
}

/** Shown only when the backend reports that the OCR service cannot read documents right now. */
function OcrServiceBadge({ status }: { status: Extract<BackendStatus, { state: 'online' }> }) {
  const { t } = useTranslation()
  const state = status.health.ocr_service
  if (state !== 'unreachable' && state !== 'not_configured' && state !== 'degraded') return null
  const degraded = state === 'degraded'
  return (
    <span
      className={`flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm font-semibold whitespace-nowrap ${
        degraded
          ? 'border-[#ecdfb6] bg-pastel-butter text-butter-ink'
          : 'border-[#eed3ce] bg-pastel-rose text-rose-ink'
      }`}
      role="status"
    >
      <TriangleAlert className="size-4" aria-hidden />
      {degraded ? t('status.ocrDegraded') : t('status.ocrUnavailable')}
    </span>
  )
}
