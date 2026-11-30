import { CircleX, FlaskConical, Info, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

const VARIANTS: Record<string, { box: string; icon: LucideIcon }> = {
  error: { box: 'border-red-200 bg-red-50 text-red-800', icon: CircleX },
  warning: { box: 'border-amber-200 bg-amber-50 text-amber-900', icon: TriangleAlert },
  info: { box: 'border-blue-200 bg-blue-50 text-blue-900', icon: Info },
  simulated: { box: 'border-amber-300 bg-amber-50 text-amber-900', icon: FlaskConical },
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
      className={`flex gap-3 rounded-md border px-4 py-3 text-sm ${box}`}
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
