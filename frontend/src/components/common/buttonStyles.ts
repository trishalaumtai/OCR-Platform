/**
 * Shared button looks, so every page uses the same bold, rounded (pill) buttons.
 * The primary button is a soft gold-to-bronze wash with cream text; nothing is navy or near-black.
 */
export const PRIMARY_BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-full bg-linear-to-r from-gold to-bronze px-5 py-2.5 text-sm font-bold text-on-accent shadow-soft-sm transition hover:-translate-y-px hover:shadow-soft hover:brightness-[1.04] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-gold active:translate-y-0 disabled:translate-y-0 disabled:cursor-not-allowed disabled:bg-none disabled:bg-line disabled:text-muted disabled:shadow-none'

export const SECONDARY_BUTTON =
  'inline-flex items-center justify-center gap-1.5 rounded-full border border-line bg-surface px-4 py-1.5 text-sm font-semibold text-bronze shadow-soft-sm transition hover:border-gold/50 hover:bg-cream focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-gold disabled:cursor-not-allowed disabled:opacity-50'
