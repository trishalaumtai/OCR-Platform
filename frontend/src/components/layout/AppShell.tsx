import { useTranslation } from 'react-i18next'
import { Outlet } from 'react-router'
import { useBackendHealth } from '../../hooks/useBackendHealth'
import { AssistantPanel } from '../assistant/AssistantPanel'
import { Sidebar } from './Sidebar'
import { TopBar } from './TopBar'

/** Fixed sidebar + header, with the current page rendered in the main workspace, and the AI assistant. */
export function AppShell() {
  const { t } = useTranslation()
  const { status, refresh } = useBackendHealth()

  return (
    <div className="flex h-full">
      {/* First Tab stop: lets keyboard users skip the sidebar and header on every page. */}
      <a
        href="#main"
        className="text-brand-950 bg-brand-300 sr-only z-50 rounded-full px-4 py-2 text-sm font-bold shadow-lg focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        {t('shell.skipToContent')}
      </a>
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar status={status} onRetry={refresh} />
        <main id="main" tabIndex={-1} className="relative flex-1 overflow-y-auto outline-none">
          <Outlet />
        </main>
      </div>
      {/* Mounted once for the whole app, so the conversation survives moving between pages. */}
      <AssistantPanel />
    </div>
  )
}
