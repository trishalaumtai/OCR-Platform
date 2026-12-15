/**
 * Shared button looks, so every page uses the same bold, rounded (pill) buttons.
 * Primary: a warm light-gold → bronze wash with dark ink (5:1 contrast at both ends of the
 * gradient). Secondary: white with a pastel sand border and bronze ink. Pastel: a peach pill for
 * the friendliest action on a page (e.g. Browse files). Nothing is navy or near-black.
 */
export const PRIMARY_BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-full bg-linear-to-r from-gold-light to-bronze-light px-5 py-2.5 text-sm font-bold text-ink shadow-soft-sm transition hover:-translate-y-px hover:shadow-soft hover:brightness-[1.03] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze active:translate-y-0 disabled:translate-y-0 disabled:cursor-not-allowed disabled:bg-none disabled:bg-line disabled:text-muted disabled:shadow-none'

export const SECONDARY_BUTTON =
  'inline-flex items-center justify-center gap-1.5 rounded-full border border-sand-mid/70 bg-surface px-4 py-1.5 text-sm font-semibold text-bronze shadow-soft-sm transition hover:border-peach-mid hover:bg-cream focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze disabled:cursor-not-allowed disabled:opacity-50'

/** Peach pill: a coloured, friendly secondary action (Browse files, suggestions). */
export const PASTEL_BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-full border border-peach-mid/80 bg-pastel-peach px-5 py-2 text-sm font-bold text-peach-ink shadow-soft-sm transition hover:-translate-y-px hover:border-rose-mid hover:bg-pastel-rose hover:shadow-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze active:translate-y-0 disabled:translate-y-0 disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none'
