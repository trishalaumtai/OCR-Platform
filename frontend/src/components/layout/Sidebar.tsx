import {
  FilePlus2,
  FileSearch,
  FolderOpen,
  Lightbulb,
  ScanText,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router'

interface NavItem {
  /** Translation key under shell.nav. */
  label: string
  icon: LucideIcon
  to: string
}

const NAV_ITEMS: NavItem[] = [
  { label: 'newDocument', icon: FilePlus2, to: '/upload' },
  { label: 'review', icon: FileSearch, to: '/review' },
  { label: 'documents', icon: FolderOpen, to: '/documents' },
  { label: 'privacy', icon: ShieldCheck, to: '/privacy' },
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
      className={`${open ? 'flex' : 'hidden'} w-16 shrink-0 flex-col border-r border-line bg-cream md:w-64`}
    >
      <div className="flex h-16 items-center justify-center gap-2.5 px-3 md:justify-start md:px-5">
        <span className="accent-wash flex size-10 shrink-0 items-center justify-center rounded-[14px] shadow-soft-sm ring-1 ring-gold/25">
          <ScanText className="size-4.5 text-bronze" aria-hidden />
        </span>
        <span className="hidden text-lg font-extrabold tracking-tight text-ink md:inline">
          {t('shell.brand.first')} <span className="text-bronze">{t('shell.brand.second')}</span>
        </span>
      </div>

      <nav className="flex-1 space-y-1.5 p-2 pt-4 md:p-4" aria-label={t('shell.nav.label')}>
        {NAV_ITEMS.map(({ label: key, icon: Icon, to }) => {
          const label = t(`shell.nav.${key}`)
          return (
            <NavLink
              key={key}
              to={to}
              title={label}
              className={({ isActive }) =>
                `flex items-center justify-center gap-3 rounded-full px-3 py-2.5 text-sm transition md:justify-start ${
                  isActive
                    ? 'bg-pastel-sand font-bold text-sand-ink shadow-soft-sm'
                    : 'text-body hover:bg-surface/70 hover:text-ink'
                }`
              }
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              <span className="sr-only md:not-sr-only">{label}</span>
            </NavLink>
          )
        })}
      </nav>

      {/* Helpful tip card, styled like the promo card in a dashboard sidebar. */}
      <div className="accent-wash m-4 hidden rounded-panel p-4 shadow-soft-sm ring-1 ring-white/60 md:block">
        <span className="flex size-9 items-center justify-center rounded-[14px] bg-surface/70 text-bronze">
          <Lightbulb className="size-5" aria-hidden />
        </span>
        <p className="mt-3 text-sm font-bold text-ink">{t('shell.tip.title')}</p>
        <p className="mt-1 text-xs leading-relaxed text-body">{t('shell.tip.body')}</p>
      </div>
      <p className="hidden px-5 pb-4 text-xs text-body md:block">
        {t('shell.version', { version: '0.1.0' })}
      </p>
    </aside>
  )
}
