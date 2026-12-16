import type { ReactNode } from 'react'

/**
 * Each area keeps its hue as a 3px rule at the start of its header (documents lilac, batches
 * butter, review panels sky/peach, and so on). The header itself stays white: colour is an accent,
 * not a fill.
 */
const HEADER_RULES = {
  peach: 'bg-peach-mid',
  rose: 'bg-rose-mid',
  sand: 'bg-sand-mid',
  butter: 'bg-butter-mid',
  sage: 'bg-sage-mid',
  mint: 'bg-mint-mid',
  sky: 'bg-sky-mid',
  lilac: 'bg-lilac-mid',
} as const

export type PanelTone = keyof typeof HEADER_RULES

/** A rounded white section with an optional header row. `tone` adds a thin pastel rule beside the title. */
export function Panel({
  title,
  actions,
  children,
  className = '',
  id,
  tone,
}: {
  title?: string
  actions?: ReactNode
  children: ReactNode
  className?: string
  id?: string
  tone?: PanelTone
}) {
  return (
    <section id={id} className={`card ${className}`}>
      {title && (
        <header className="rounded-t-card border-line-soft bg-surface relative flex items-center justify-between border-b px-5 py-3.5">
          {tone && (
            <span
              aria-hidden
              className={`absolute top-3 bottom-3 left-5 w-[3px] rounded-full ${HEADER_RULES[tone]}`}
            />
          )}
          <h2 className={`text-ink text-lg font-bold tracking-tight ${tone ? 'pl-3.5' : ''}`}>
            {title}
          </h2>
          {actions}
        </header>
      )}
      {children}
    </section>
  )
}
