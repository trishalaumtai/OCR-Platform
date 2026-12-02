import { FlaskConical, RefreshCw, Server } from 'lucide-react'
import type { BackendStatus } from '../../hooks/useBackendHealth'
import { StatusDot } from '../common/StatusDot'

interface TopBarProps {
  status: BackendStatus
  onRetry: () => void
}

export function TopBar({ status, onRetry }: TopBarProps) {
  return (
    <header className="flex h-16 shrink-0 items-center justify-end gap-2 border-b border-stone-200/70 bg-white/80 px-3 backdrop-blur sm:gap-3 sm:px-6">
      {status.state === 'online' && <IntegrationModeBadge status={status} />}

      <div
        className="flex items-center gap-2 rounded-full border border-stone-200 bg-white px-3 py-1.5 text-sm font-medium"
        title={status.state === 'offline' ? status.message : undefined}
        role="status"
      >
        <Server className="size-4 text-stone-500" aria-hidden />
        {status.state === 'checking' && (
          <>
            <StatusDot tone="neutral" /> Connecting…
          </>
        )}
        {status.state === 'online' && (
          <>
            <StatusDot tone="success" /> <span className="hidden sm:inline">Backend connected</span>
            <span className="sm:hidden">Online</span>
          </>
        )}
        {status.state === 'offline' && (
          <>
            <StatusDot tone="danger" />{' '}
            <span className="hidden sm:inline">Backend unavailable</span>
            <span className="sm:hidden">Offline</span>
            <button
              type="button"
              onClick={onRetry}
              className="ml-1 rounded p-0.5 text-stone-500 hover:bg-stone-100 hover:text-stone-800"
              aria-label="Retry connection"
            >
              <RefreshCw className="size-3.5" />
            </button>
          </>
        )}
      </div>
    </header>
  )
}

function IntegrationModeBadge({ status }: { status: Extract<BackendStatus, { state: 'online' }> }) {
  const { ocr_mode, live_service_configured } = status.health
  if (ocr_mode === 'mock') {
    return (
      <span
        className="flex items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-3 py-1.5 text-sm font-semibold whitespace-nowrap text-violet-800"
        title="OCR results are predefined samples. No document is actually recognised."
      >
        <FlaskConical className="size-4" aria-hidden />
        Mock<span className="hidden sm:inline"> mode · simulated OCR</span>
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
      Live OCR {live_service_configured ? '' : '· not configured'}
    </span>
  )
}
