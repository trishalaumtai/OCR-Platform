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
        {/* A tiny multi-hue accent so every page opens with colour, not only text. */}
        <span
          aria-hidden
          className="mb-2.5 block h-1.5 w-16 rounded-full bg-linear-to-r from-peach-mid via-rose-mid to-lilac-mid"
        />
        <h1 className="text-[30px] font-extrabold tracking-[-0.02em] break-words text-ink sm:text-[34px]">
          {title}
        </h1>
        {description && <p className="mt-1 text-sm text-body">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
    </div>
  )
}
