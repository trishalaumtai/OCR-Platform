import { FlaskConical, RefreshCw, Server } from 'lucide-react'
import type { BackendStatus } from '../../hooks/useBackendHealth'
import { StatusDot } from '../common/StatusDot'

interface TopBarProps {
  status: BackendStatus
  onRetry: () => void
}

export function TopBar({ status, onRetry }: TopBarProps) {
  return (
    <header className="flex h-14 shrink-0 items-center justify-end gap-2 border-b border-slate-200 bg-white px-3 sm:gap-3 sm:px-6">
      {status.state === 'online' && <IntegrationModeBadge status={status} />}

      <div
        className="flex items-center gap-2 rounded-md border border-slate-200 px-2.5 py-1 text-sm"
        title={status.state === 'offline' ? status.message : undefined}
        role="status"
      >
        <Server className="size-4 text-slate-500" aria-hidden />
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
              className="ml-1 rounded p-0.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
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
        className="flex items-center gap-1.5 rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1 text-sm font-medium whitespace-nowrap text-amber-800"
        title="OCR results are predefined samples. No document is actually recognised."
      >
        <FlaskConical className="size-4" aria-hidden />
        Mock<span className="hidden sm:inline"> mode · simulated OCR</span>
      </span>
    )
  }
  return (
    <span
      className={`flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-sm font-medium ${
        live_service_configured
          ? 'border-blue-200 bg-blue-50 text-blue-800'
          : 'border-red-200 bg-red-50 text-red-800'
      }`}
    >
      Live OCR {live_service_configured ? '' : '· not configured'}
    </span>
  )
}
