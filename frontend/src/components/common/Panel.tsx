import type { ReactNode } from 'react'

/** A rounded white section with an optional header row. */
export function Panel({
  title,
  actions,
  children,
  className = '',
  id,
}: {
  title?: string
  actions?: ReactNode
  children: ReactNode
  className?: string
  id?: string
}) {
  return (
    <section id={id} className={`card ${className}`}>
      {title && (
        <header className="flex items-center justify-between border-b border-line-soft px-5 py-3.5">
          <h2 className="text-lg font-bold tracking-tight text-ink">{title}</h2>
          {actions}
        </header>
      )}
      {children}
    </section>
  )
}
