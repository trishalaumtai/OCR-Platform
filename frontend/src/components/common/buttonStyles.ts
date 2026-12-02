/**
 * Shared button looks, so every page uses the same bold, rounded (pill) buttons.
 * The primary button is golden yellow with dark brown text (white text would be unreadable on yellow).
 */
export const PRIMARY_BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-full bg-linear-to-r from-brand-300 to-brand-500 px-5 py-2.5 text-sm font-bold text-brand-950 shadow-lg shadow-brand-500/30 transition hover:-translate-y-px hover:shadow-xl hover:from-brand-400 hover:to-brand-600 hover:shadow-brand-500/35 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 active:translate-y-0 disabled:translate-y-0 disabled:cursor-not-allowed disabled:from-stone-200 disabled:to-stone-200 disabled:text-stone-500 disabled:shadow-none'

export const SECONDARY_BUTTON =
  'inline-flex items-center justify-center gap-1.5 rounded-full border border-brand-200 bg-white px-4 py-1.5 text-sm font-semibold text-brand-700 shadow-xs transition hover:border-brand-300 hover:bg-brand-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:cursor-not-allowed disabled:opacity-50'
