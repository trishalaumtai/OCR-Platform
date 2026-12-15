import { useTranslation } from 'react-i18next'
import { Outlet } from 'react-router'
import { useBackendHealth } from '../../hooks/useBackendHealth'
import { useSidebarOpen } from '../../hooks/useSidebarOpen'
import { AssistantPanel } from '../assistant/AssistantPanel'
import { SIDEBAR_ID, Sidebar } from './Sidebar'
import { TopBar } from './TopBar'

/**
 * Sidebar + header, with the current page rendered in the main workspace, and the AI assistant.
 * The sidebar can be closed from the header to give the document more room.
 */
export function AppShell() {
  const { t } = useTranslation()
  const { status, refresh } = useBackendHealth()
  const [sidebarOpen, toggleSidebar] = useSidebarOpen()

  return (
    <div className="flex h-full">
      {/* First Tab stop: lets keyboard users skip the sidebar and header on every page. */}
      <a
        href="#main"
        className="sr-only z-50 rounded-full bg-pastel-butter px-4 py-2 text-sm font-bold text-butter-ink shadow-soft focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        {t('shell.skipToContent')}
      </a>
      <Sidebar open={sidebarOpen} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          status={status}
          onRetry={refresh}
          sidebar={{ open: sidebarOpen, onToggle: toggleSidebar, controls: SIDEBAR_ID }}
        />
        <main id="main" tabIndex={-1} className="relative flex-1 overflow-y-auto outline-none">
          <Outlet />
        </main>
      </div>
      {/* Mounted once for the whole app, so the conversation survives moving between pages. */}
      <AssistantPanel />
    </div>
  )
}
