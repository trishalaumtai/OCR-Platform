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
 * Per-destination pastels: peach for a new document, sky for review, lilac for the document
 * library, sage for privacy. The icon tile keeps its colour when inactive; the active pill adds
 * the matching soft surface, ink text and a 1px mid-tone ring.
 */
const NAV_TONES = {
  peach: {
    active: 'bg-pastel-peach font-bold text-peach-ink ring-1 ring-peach-mid/60 shadow-soft-sm',
    tile: 'bg-pastel-apricot text-apricot-ink ring-1 ring-apricot-mid/50',
    tileActive: 'bg-surface/80 text-peach-ink ring-1 ring-white/70',
  },
  sky: {
    active: 'bg-pastel-sky font-bold text-sky-ink ring-1 ring-sky-mid/60 shadow-soft-sm',
    tile: 'bg-pastel-sky text-sky-ink ring-1 ring-sky-mid/50',
    tileActive: 'bg-surface/80 text-sky-ink ring-1 ring-white/70',
  },
  lilac: {
    active: 'bg-pastel-lilac font-bold text-lilac-ink ring-1 ring-lilac-mid/60 shadow-soft-sm',
    tile: 'bg-pastel-periwinkle text-periwinkle-ink ring-1 ring-periwinkle-mid/50',
    tileActive: 'bg-surface/80 text-lilac-ink ring-1 ring-white/70',
  },
  sage: {
    active: 'bg-pastel-sage font-bold text-sage-ink ring-1 ring-sage-mid/60 shadow-soft-sm',
    tile: 'bg-pastel-mint text-mint-ink ring-1 ring-mint-mid/50',
    tileActive: 'bg-surface/80 text-sage-ink ring-1 ring-white/70',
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
      className={`${open ? 'flex' : 'hidden'} sidebar-wash w-16 shrink-0 flex-col border-r border-peach-mid/30 md:w-64`}
    >
      <div className="flex h-16 items-center justify-center gap-2.5 px-3 md:justify-start md:px-5">
        <span className="hero-wash flex size-10 shrink-0 items-center justify-center rounded-[14px] shadow-soft-sm ring-1 ring-white/80">
          <ScanText className="size-4.5 text-bronze" aria-hidden />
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
                    : 'text-body hover:bg-surface/70 hover:text-ink'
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

      {/* Helpful tip card: the liveliest surface in the rail (peach → rose → lilac → sky). */}
      <div className="hero-wash relative m-4 hidden overflow-hidden rounded-panel p-4 shadow-soft-sm ring-1 ring-white/70 md:block">
        <span className="absolute -top-6 -right-5 size-16 rounded-full bg-pastel-butter/70" aria-hidden />
        <span className="absolute -bottom-8 right-6 size-14 rounded-full bg-pastel-sky/60" aria-hidden />
        <span className="relative flex size-9 items-center justify-center rounded-[14px] bg-pastel-butter text-butter-ink ring-1 ring-butter-mid/70">
          <Lightbulb className="size-5" aria-hidden />
        </span>
        <p className="relative mt-3 text-sm font-bold text-ink">{t('shell.tip.title')}</p>
        <p className="relative mt-1 text-xs leading-relaxed text-body">{t('shell.tip.body')}</p>
        <span aria-hidden className="relative mt-3 flex gap-1.5">
          <span className="size-1.5 rounded-full bg-peach-mid" />
          <span className="size-1.5 rounded-full bg-rose-mid" />
          <span className="size-1.5 rounded-full bg-sky-mid" />
        </span>
      </div>
      <p className="hidden px-5 pb-4 text-xs text-body md:block">
        {t('shell.version', { version: '0.1.0' })}
      </p>
    </aside>
  )
}
