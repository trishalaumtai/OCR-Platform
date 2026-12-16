import {
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  ScanText,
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
    <header className="border-line bg-surface flex h-16 shrink-0 items-center justify-end gap-2 border-b px-3 sm:gap-3 sm:px-6">
      {/* Phones have no sidebar: the brand mark sits at the start of the header instead. */}
      <span className="mr-auto flex items-center gap-2 md:hidden">
        <span className="bg-amber ring-gold/60 flex size-9 items-center justify-center rounded-[12px] ring-1">
          <ScanText className="text-on-amber size-4.5" aria-hidden />
        </span>
        <span className="text-ink hidden text-base font-extrabold tracking-tight min-[420px]:inline">
          {t('shell.brand.first')} <span className="text-bronze">{t('shell.brand.second')}</span>
        </span>
      </span>
      {sidebar && (
        <button
          type="button"
          onClick={sidebar.onToggle}
          aria-expanded={sidebar.open}
          aria-controls={sidebar.controls}
          aria-label={sidebar.open ? t('shell.sidebar.hide') : t('shell.sidebar.show')}
          title={sidebar.open ? t('shell.sidebar.hide') : t('shell.sidebar.show')}
          className="text-body hover:bg-pastel-peach hover:text-peach-ink mr-auto hidden rounded-full p-2 transition md:inline-flex"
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
        className={`shadow-soft-sm flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm font-semibold ${
          status.state === 'online'
            ? 'border-sage-mid/70 bg-pastel-sage text-sage-ink'
            : status.state === 'offline'
              ? 'border-rose-mid/70 bg-pastel-rose text-rose-ink'
              : 'border-sand-mid/70 bg-pastel-sand text-sand-ink'
        }`}
        title={status.state === 'offline' ? errorText(t, i18n.language, status) : undefined}
        role="status"
      >
        <Server className="size-4 opacity-70" aria-hidden />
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
              className="text-rose-ink hover:bg-surface/80 hover:text-ink ml-1 rounded-full p-0.5"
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
          ? 'border-butter-mid/70 bg-pastel-butter text-butter-ink'
          : 'border-sky-mid/70 bg-pastel-sky text-sky-ink'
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
    <div className="border-peach-mid/40 bg-surface shadow-soft-sm flex items-center gap-1.5 rounded-full border py-1 pr-1 pl-1.5 text-sm font-medium">
      <span className="bg-pastel-peach text-peach-ink flex size-6 items-center justify-center rounded-full">
        <UserRound className="size-3.5" aria-hidden />
      </span>
      <span className="hidden max-w-32 truncate lg:inline">{user.username}</span>
      <button
        type="button"
        onClick={() => void signOut()}
        className="text-body hover:bg-pastel-rose hover:text-rose-ink inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap"
        title={t('auth.signOutTitle', { name: user.username })}
        aria-label={t('auth.signOut')}
      >
        <LogOut className="size-3.5" aria-hidden />{' '}
        <span className="hidden sm:inline">{t('auth.signOut')}</span>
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
          ? 'border-butter-mid/70 bg-pastel-butter text-butter-ink'
          : 'border-rose-mid/60 bg-pastel-rose text-rose-ink'
      }`}
      role="status"
    >
      <TriangleAlert className="size-4" aria-hidden />
      {degraded ? t('status.ocrDegraded') : t('status.ocrUnavailable')}
    </span>
  )
}
