import type { ReactNode } from 'react'

/** A bordered white section with an optional header row. */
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
        <header className="flex items-center justify-between border-b border-stone-100 px-5 py-3">
          <h2 className="text-[15px] font-bold tracking-tight text-stone-800">{title}</h2>
          {actions}
        </header>
      )}
      {children}
    </section>
  )
}
