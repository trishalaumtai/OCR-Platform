import { Outlet } from 'react-router'
import { useBackendHealth } from '../../hooks/useBackendHealth'
import { AssistantPanel } from '../assistant/AssistantPanel'
import { Sidebar } from './Sidebar'
import { TopBar } from './TopBar'

/** Fixed sidebar + header, with the current page rendered in the main workspace, and the AI assistant. */
export function AppShell() {
  const { status, refresh } = useBackendHealth()

  return (
    <div className="flex h-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar status={status} onRetry={refresh} />
        <main className="relative flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
      {/* Mounted once for the whole app, so the conversation survives moving between pages. */}
      <AssistantPanel />
    </div>
  )
}
