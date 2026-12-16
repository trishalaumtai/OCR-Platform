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
const ACTIVE_NAV = 'bg-amber-light font-bold text-brown-deep ring-1 ring-amber/60 shadow-soft-sm'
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
    // Tablets and desktops only: phones use the bottom tab bar (MobileNav) and keep the full
    // width for the document. Closed: removed from view and from the Tab order (the header
    // button opens it again).
    <aside
      id={SIDEBAR_ID}
      hidden={!open}
      className={`${open ? 'md:flex' : ''} border-line bg-surface hidden w-64 shrink-0 flex-col border-r`}
    >
      <div className="flex h-16 items-center gap-2.5 px-5">
        <span className="bg-amber shadow-soft-sm ring-gold/60 flex size-10 shrink-0 items-center justify-center rounded-[14px] ring-1">
          <ScanText className="text-on-amber size-4.5" aria-hidden />
        </span>
        <span className="text-ink text-lg font-extrabold tracking-tight">
          {t('shell.brand.first')} <span className="text-bronze">{t('shell.brand.second')}</span>
        </span>
      </div>

      <nav className="flex-1 space-y-1.5 p-4" aria-label={t('shell.nav.label')}>
        {NAV_ITEMS.map(({ label: key, icon: Icon, to, tone }) => {
          const label = t(`shell.nav.${key}`)
          const colours = NAV_TONES[tone]
          return (
            <NavLink
              key={key}
              to={to}
              title={label}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-full px-3 py-2.5 text-sm transition ${
                  isActive ? colours.active : 'text-body hover:bg-cream hover:text-ink'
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
                  <span>{label}</span>
                </>
              )}
            </NavLink>
          )
        })}
      </nav>

      {/* Helpful tip card: white with one small butter icon tile, no tinted block. */}
      <div className="rounded-panel border-butter-mid/70 bg-pastel-butter shadow-soft-sm relative m-4 overflow-hidden border p-4">
        <span className="bg-amber text-on-amber ring-gold/60 relative flex size-9 items-center justify-center rounded-[14px] ring-1">
          <Lightbulb className="size-5" aria-hidden />
        </span>
        <p className="text-ink relative mt-3 text-sm font-bold">{t('shell.tip.title')}</p>
        <p className="text-ink/80 relative mt-1 text-xs leading-relaxed">{t('shell.tip.body')}</p>
      </div>
      <p className="text-body px-5 pb-4 text-xs">{t('shell.version', { version: '0.1.0' })}</p>
    </aside>
  )
}

/**
 * Phones: the same destinations as a bottom tab bar (icon above a short label), fixed to the
 * bottom edge and clear of the home indicator. The active tab gets the amber tile and bold label.
 */
export function MobileNav() {
  const { t } = useTranslation()
  return (
    <nav
      aria-label={t('shell.nav.label')}
      className="border-line bg-surface/95 fixed inset-x-0 bottom-0 z-20 border-t pb-[env(safe-area-inset-bottom)] shadow-[0_-4px_16px_rgb(43_41_37/0.06)] backdrop-blur md:hidden"
    >
      <ul className="grid grid-cols-4">
        {NAV_ITEMS.map(({ label: key, icon: Icon, to, tone }) => {
          const label = t(`shell.nav.short.${key}`)
          return (
            <li key={key}>
              <NavLink
                to={to}
                aria-label={t(`shell.nav.${key}`)}
                className={({ isActive }) =>
                  `flex flex-col items-center gap-1 px-1 pt-2 pb-1.5 text-[11px] leading-tight transition ${
                    isActive ? 'text-brown-deep font-bold' : 'text-body font-medium'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <span
                      className={`flex h-7 w-12 items-center justify-center rounded-full transition ${
                        isActive ? NAV_TONES[tone].tileActive : 'text-muted'
                      }`}
                    >
                      <Icon className="size-4.5" aria-hidden />
                    </span>
                    <span className="max-w-full truncate">{label}</span>
                  </>
                )}
              </NavLink>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
