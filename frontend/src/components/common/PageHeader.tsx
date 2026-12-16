import type { ReactNode } from 'react'

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: string
  actions?: ReactNode
}) {
  return (
    // Wraps on narrow screens so the actions move under the title instead of off the screen.
    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
      <div className="min-w-0">
        {/* One thin AKAL amber rule: flat colour, no decorative gradient. */}
        <span aria-hidden className="bg-amber mb-2.5 block h-[3px] w-16 rounded-full" />
        <h1 className="text-ink text-[30px] font-extrabold tracking-[-0.02em] break-words sm:text-[34px]">
          {title}
        </h1>
        {description && <p className="text-body mt-1 text-sm">{description}</p>}
      </div>
      {actions && <div className="flex max-w-full min-w-0 flex-wrap gap-2">{actions}</div>}
    </div>
  )
}
