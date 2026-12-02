import { CircleX, FlaskConical, Info, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

const VARIANTS: Record<string, { box: string; icon: LucideIcon }> = {
  error: { box: 'border-red-200 bg-red-50 text-red-800', icon: CircleX },
  warning: { box: 'border-orange-200 bg-orange-50 text-orange-900', icon: TriangleAlert },
  info: { box: 'border-sky-200 bg-sky-50 text-sky-900', icon: Info },
  simulated: { box: 'border-violet-200 bg-violet-50 text-violet-900', icon: FlaskConical },
}

interface AlertProps {
  variant: 'error' | 'warning' | 'info' | 'simulated'
  title?: string
  children: ReactNode
}

export function Alert({ variant, title, children }: AlertProps) {
  const { box, icon: Icon } = VARIANTS[variant]
  return (
    <div
      className={`flex gap-3 rounded-2xl border px-4 py-3 text-sm ${box}`}
      role={variant === 'error' ? 'alert' : 'status'}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0">
        {title && <p className="font-medium">{title}</p>}
        <div className={title ? 'mt-0.5' : undefined}>{children}</div>
      </div>
    </div>
  )
}
