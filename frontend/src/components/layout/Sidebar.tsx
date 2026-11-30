import { FilePlus2, FileSearch, History, ScanText, Settings, type LucideIcon } from 'lucide-react'
import { NavLink } from 'react-router'

interface NavItem {
  label: string
  icon: LucideIcon
  to?: string // undefined = planned feature, shown but not clickable
}

const NAV_ITEMS: NavItem[] = [
  { label: 'New Document', icon: FilePlus2, to: '/upload' },
  { label: 'Document Review', icon: FileSearch, to: '/review' },
  { label: 'History', icon: History },
  { label: 'Settings', icon: Settings },
]

export function Sidebar() {
  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex h-14 items-center gap-2 border-b border-slate-200 px-4">
        <ScanText className="size-5 text-blue-600" aria-hidden />
        <span className="font-semibold tracking-tight">OCR Platform</span>
      </div>

      <nav className="flex-1 space-y-1 p-3" aria-label="Main">
        {NAV_ITEMS.map(({ label, icon: Icon, to }) =>
          to ? (
            <NavLink
              key={label}
              to={to}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium ${
                  isActive
                    ? 'bg-blue-50 text-blue-700'
                    : 'text-slate-700 hover:bg-slate-100 hover:text-slate-900'
                }`
              }
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </NavLink>
          ) : (
            <div
              key={label}
              className="flex cursor-not-allowed items-center gap-3 rounded-md px-3 py-2 text-sm text-slate-400"
              aria-disabled="true"
              title="Planned for a later milestone"
            >
              <Icon className="size-4" aria-hidden />
              {label}
              <span className="ml-auto rounded border border-slate-200 px-1.5 text-[10px] font-medium tracking-wide uppercase">
                Soon
              </span>
            </div>
          ),
        )}
      </nav>

      <p className="border-t border-slate-200 p-4 text-xs text-slate-500">Prototype · v0.1.0</p>
    </aside>
  )
}
