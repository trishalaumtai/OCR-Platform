/**
 * Shared button looks, so every page uses the same bold, rounded (pill) buttons.
 * Primary: flat solid dark brown with white text (AA, 8.0:1) and an amber hover/focus ring.
 * Secondary: white with a 1px hairline and dark-brown text.
 * Amber: a flat amber pill for the friendliest action on a page (e.g. Browse files), ink 6.4:1.
 */
export const PRIMARY_BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-full bg-brown-deep px-5 py-2.5 text-sm font-bold text-white shadow-soft-sm transition hover:bg-brown-deep/90 hover:ring-2 hover:ring-amber/40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber disabled:cursor-not-allowed disabled:bg-line disabled:text-muted disabled:shadow-none'

export const SECONDARY_BUTTON =
  'inline-flex items-center justify-center gap-1.5 rounded-full border border-line bg-surface px-4 py-1.5 text-sm font-semibold text-brown-deep shadow-soft-sm transition hover:border-amber/60 hover:bg-cream focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber disabled:cursor-not-allowed disabled:opacity-50'

/** Amber pill: the main call to action on a page (Browse files). Ink-on-amber #3A2A12 is AA. */
export const PASTEL_BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-full border border-gold bg-amber px-5 py-2 text-sm font-bold text-on-amber shadow-soft-sm transition hover:-translate-y-px hover:border-bronze-strong hover:bg-gold hover:shadow-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brown-deep active:translate-y-0 disabled:translate-y-0 disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none'
