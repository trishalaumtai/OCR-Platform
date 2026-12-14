import {
  FilePlus2,
  FileSearch,
  FolderOpen,
  GitCompareArrows,
  Lightbulb,
  ScanText,
  Settings,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router'

interface NavItem {
  /** Translation key under shell.nav. */
  label: string
  icon: LucideIcon
  to?: string // undefined = planned feature, shown but not clickable
}

const NAV_ITEMS: NavItem[] = [
  { label: 'newDocument', icon: FilePlus2, to: '/upload' },
  { label: 'review', icon: FileSearch, to: '/review' },
  { label: 'documents', icon: FolderOpen, to: '/documents' },
  { label: 'compare', icon: GitCompareArrows, to: '/compare' },
  { label: 'privacy', icon: ShieldCheck, to: '/privacy' },
  { label: 'settings', icon: Settings },
]

/** The sidebar's element id, for the header's open/close button (aria-controls). */
export const SIDEBAR_ID = 'app-sidebar'

export function Sidebar({ open = true }: { open?: boolean }) {
  const { t } = useTranslation()
  return (
    // Icons only below the md breakpoint, so phones keep most of the width for the document.
    // Closed: removed from view and from the Tab order (the header button opens it again).
    <aside
      id={SIDEBAR_ID}
      hidden={!open}
      className={`${open ? 'flex' : 'hidden'} w-16 shrink-0 flex-col border-r border-stone-200/70 bg-white md:w-64`}
    >
      <div className="flex h-16 items-center justify-center gap-2.5 px-3 md:justify-start md:px-5">
        <span className="from-brand-400 to-brand-600 shadow-brand-500/30 flex size-9 shrink-0 items-center justify-center rounded-xl bg-linear-to-br shadow-sm">
          <ScanText className="text-brand-950 size-4.5" aria-hidden />
        </span>
        <span className="hidden text-lg font-extrabold tracking-tight md:inline">
          {t('shell.brand.first')} <span className="text-brand-700">{t('shell.brand.second')}</span>
        </span>
      </div>

      <nav className="flex-1 space-y-1.5 p-2 pt-4 md:p-4" aria-label={t('shell.nav.label')}>
        {NAV_ITEMS.map(({ label: key, icon: Icon, to }) => {
          const label = t(`shell.nav.${key}`)
          return to ? (
            <NavLink
              key={key}
              to={to}
              title={label}
              className={({ isActive }) =>
                `flex items-center justify-center gap-3 rounded-xl px-3 py-2.5 text-sm transition md:justify-start ${
                  isActive
                    ? 'bg-brand-100/80 text-brand-800 font-bold'
                    : 'hover:bg-brand-50/60 text-stone-700 hover:text-stone-800'
                }`
              }
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              <span className="sr-only md:not-sr-only">{label}</span>
            </NavLink>
          ) : (
            <div
              key={key}
              className="flex cursor-not-allowed items-center justify-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-stone-400 md:justify-start"
              aria-disabled="true"
              title={t('shell.nav.planned')}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              <span className="sr-only md:not-sr-only">{label}</span>
              <span className="ml-auto hidden rounded-full bg-stone-100 px-2 py-0.5 text-[10px] font-semibold tracking-wide text-stone-500 uppercase md:inline">
                {t('shell.nav.soon')}
              </span>
            </div>
          )
        })}
      </nav>

      {/* Helpful tip card, styled like the promo card in a dashboard sidebar. */}
      <div className="from-brand-200 to-brand-400 shadow-brand-500/25 text-brand-950 m-4 hidden rounded-2xl bg-linear-to-br p-4 shadow-lg md:block">
        <span className="flex size-9 items-center justify-center rounded-xl bg-white/50">
          <Lightbulb className="size-5" aria-hidden />
        </span>
        <p className="mt-3 text-sm font-bold">{t('shell.tip.title')}</p>
        <p className="mt-1 text-xs leading-relaxed">{t('shell.tip.body')}</p>
      </div>
      <p className="hidden px-5 pb-4 text-xs text-stone-500 md:block">
        {t('shell.version', { version: '0.1.0' })}
      </p>
    </aside>
  )
}
