import type { ReactNode } from 'react'

/**
 * Flat pastel fills for panel headers, so each area is recognisable at a glance (documents
 * lilac, batches butter, review panels sky/peach, and so on). Still pale enough for ink headings.
 */
const HEADER_TONES = {
  peach: 'bg-pastel-peach',
  rose: 'bg-pastel-rose',
  sand: 'bg-pastel-sand',
  butter: 'bg-pastel-butter',
  sage: 'bg-pastel-sage',
  mint: 'bg-pastel-mint',
  sky: 'bg-pastel-sky',
  lilac: 'bg-pastel-lilac',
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
