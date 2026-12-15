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
  /** Each destination has its own pastel, so the active item is recognisable at a glance. */
  tone: keyof typeof NAV_TONES
}

/**
 * Inactive destinations keep a faint pastel icon so they stay recognisable (peach for a new
 * document, sky for review, lilac for the document library, sage for privacy). The active item is
 * unified in AKAL amber: an amber tint pill, an amber icon tile and a brown-deep label.
 */
const ACTIVE_NAV =
  'bg-amber-light font-bold text-brown-deep ring-1 ring-amber/60 shadow-soft-sm'
const ACTIVE_TILE = 'bg-amber text-on-amber ring-1 ring-gold/60'

const NAV_TONES = {
  peach: {
    active: ACTIVE_NAV,
    tile: 'bg-pastel-apricot text-apricot-ink ring-1 ring-apricot-mid/50',
    tileActive: ACTIVE_TILE,
  },
  sky: {
    active: ACTIVE_NAV,
    tile: 'bg-pastel-sky text-sky-ink ring-1 ring-sky-mid/50',
    tileActive: ACTIVE_TILE,
  },
  lilac: {
    active: ACTIVE_NAV,
    tile: 'bg-pastel-periwinkle text-periwinkle-ink ring-1 ring-periwinkle-mid/50',
    tileActive: ACTIVE_TILE,
  },
  sage: {
    active: ACTIVE_NAV,
    tile: 'bg-pastel-mint text-mint-ink ring-1 ring-mint-mid/50',
    tileActive: ACTIVE_TILE,
  },
} as const

const NAV_ITEMS: NavItem[] = [
  { label: 'newDocument', icon: FilePlus2, to: '/upload', tone: 'peach' },
  { label: 'review', icon: FileSearch, to: '/review', tone: 'sky' },
  { label: 'documents', icon: FolderOpen, to: '/documents', tone: 'lilac' },
  { label: 'privacy', icon: ShieldCheck, to: '/privacy', tone: 'sage' },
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
      className={`${open ? 'flex' : 'hidden'} w-16 shrink-0 flex-col border-r border-line bg-surface md:w-64`}
    >
      <div className="flex h-16 items-center justify-center gap-2.5 px-3 md:justify-start md:px-5">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-[14px] bg-pastel-peach shadow-soft-sm ring-1 ring-white/70">
          <ScanText className="size-4.5 text-peach-ink" aria-hidden />
        </span>
        <span className="hidden text-lg font-extrabold tracking-tight text-ink md:inline">
          {t('shell.brand.first')} <span className="text-bronze">{t('shell.brand.second')}</span>
        </span>
      </div>

      <nav className="flex-1 space-y-1.5 p-2 pt-4 md:p-4" aria-label={t('shell.nav.label')}>
        {NAV_ITEMS.map(({ label: key, icon: Icon, to, tone }) => {
          const label = t(`shell.nav.${key}`)
          const colours = NAV_TONES[tone]
          return (
            <NavLink
              key={key}
              to={to}
              title={label}
              className={({ isActive }) =>
                `flex items-center justify-center gap-3 rounded-full px-2.5 py-2.5 text-sm transition md:justify-start md:px-3 ${
                  isActive
                    ? colours.active
                    : 'text-body hover:bg-cream hover:text-ink'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <span
                    className={`flex size-7 shrink-0 items-center justify-center rounded-[10px] transition ${
                      isActive ? colours.tileActive : colours.tile
                    }`}
                  >
                    <Icon className="size-4" aria-hidden />
                  </span>
                  <span className="sr-only md:not-sr-only">{label}</span>
                </>
              )}
            </NavLink>
          )
        })}
      </nav>

      {/* Helpful tip card: white with one small butter icon tile, no tinted block. */}
      <div className="relative m-4 hidden overflow-hidden rounded-panel border border-line bg-surface p-4 shadow-soft-sm md:block">
        <span className="relative flex size-9 items-center justify-center rounded-[14px] bg-pastel-butter text-butter-ink ring-1 ring-butter-mid/50">
          <Lightbulb className="size-5" aria-hidden />
        </span>
        <p className="relative mt-3 text-sm font-bold text-ink">{t('shell.tip.title')}</p>
        <p className="relative mt-1 text-xs leading-relaxed text-body">{t('shell.tip.body')}</p>
      </div>
      <p className="hidden px-5 pb-4 text-xs text-body md:block">
        {t('shell.version', { version: '0.1.0' })}
      </p>
    </aside>
  )
}
