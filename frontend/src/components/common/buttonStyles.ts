/**
 * Shared button looks, so every page uses the same bold, rounded (pill) buttons.
 *
 * One colour means "the main step": every primary action (Process, New document, Browse files,
 * Sign in, Download) is the same flat AKAL amber pill with dark ink (#3A2A12 on #E8A33D, 6.4:1 AA)
 * and a deeper gold on hover. Dark brown is kept for text and strong borders, never a second
 * primary fill, so a page never shows two competing main buttons.
 *   PRIMARY    the main step of a page (one per area)
 *   SECONDARY  everything else: white with a hairline and dark-brown text
 *   DANGER     destructive actions (Delete): white with rose text, rose fill on hover
 */
export const PRIMARY_BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-full border border-gold bg-amber px-5 py-2.5 text-sm font-bold text-on-amber shadow-soft-sm transition hover:-translate-y-px hover:border-bronze-strong hover:bg-gold hover:shadow-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brown-deep active:translate-y-0 disabled:translate-y-0 disabled:cursor-not-allowed disabled:border-line disabled:bg-line disabled:text-muted disabled:shadow-none'

export const SECONDARY_BUTTON =
  'inline-flex items-center justify-center gap-1.5 rounded-full border border-line bg-surface px-4 py-1.5 text-sm font-semibold text-brown-deep shadow-soft-sm transition hover:border-amber/60 hover:bg-cream focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze-strong disabled:cursor-not-allowed disabled:opacity-50'

export const DANGER_BUTTON =
  'inline-flex items-center justify-center gap-1.5 rounded-full border border-rose-mid/60 bg-surface px-4 py-1.5 text-sm font-semibold text-rose-ink shadow-soft-sm transition hover:border-rose-mid hover:bg-pastel-rose focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-mid disabled:cursor-not-allowed disabled:opacity-50'

/** The same as PRIMARY_BUTTON (kept as a name for the pages that used the amber pill). */
export const PASTEL_BUTTON = PRIMARY_BUTTON
