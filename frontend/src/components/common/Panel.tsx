import type { ReactNode } from 'react'

/**
 * Pastel tints for panel headers, so each area is recognisable at a glance (documents warm,
 * batches lilac, review panels sky/peach, and so on). Still pale enough for dark ink headings.
 */
const HEADER_TONES = {
  peach: 'bg-linear-to-r from-pastel-peach/80 via-pastel-rose/45 to-transparent',
  rose: 'bg-linear-to-r from-pastel-rose/80 via-pastel-lilac/35 to-transparent',
  sand: 'bg-linear-to-r from-pastel-sand/80 via-pastel-butter/40 to-transparent',
  butter: 'bg-linear-to-r from-pastel-butter/80 via-pastel-apricot/40 to-transparent',
  sage: 'bg-linear-to-r from-pastel-sage/80 via-pastel-mint/40 to-transparent',
  mint: 'bg-linear-to-r from-pastel-mint/80 via-pastel-sky/40 to-transparent',
  sky: 'bg-linear-to-r from-pastel-sky/80 via-pastel-periwinkle/45 to-transparent',
  lilac: 'bg-linear-to-r from-pastel-lilac/80 via-pastel-periwinkle/40 to-transparent',
} as const

export type PanelTone = keyof typeof HEADER_TONES

/** A rounded white section with an optional header row. `tone` tints the header with a pastel. */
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
        <header
          className={`flex items-center justify-between rounded-t-card border-b border-line-soft px-5 py-3.5 ${
            tone ? HEADER_TONES[tone] : ''
          }`}
        >
          <h2 className="text-lg font-bold tracking-tight text-ink">{title}</h2>
          {actions}
        </header>
      )}
      {children}
    </section>
  )
}
