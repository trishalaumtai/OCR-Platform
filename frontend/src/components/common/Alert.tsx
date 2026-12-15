import { CircleX, Info, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

const VARIANTS: Record<string, { box: string; icon: LucideIcon }> = {
  error: { box: 'border-rose-mid/60 bg-pastel-rose text-rose-ink', icon: CircleX },
  warning: { box: 'border-butter-mid/70 bg-pastel-butter text-butter-ink', icon: TriangleAlert },
  info: { box: 'border-sky-mid/60 bg-pastel-sky text-sky-ink', icon: Info },
}

interface AlertProps {
  variant: 'error' | 'warning' | 'info'
  title?: string
  children: ReactNode
}

export function Alert({ variant, title, children }: AlertProps) {
  const { box, icon: Icon } = VARIANTS[variant]
  return (
    <div
      className={`flex gap-3 rounded-panel border px-4 py-3 text-sm ${box}`}
      role={variant === 'error' ? 'alert' : 'status'}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0">
        {title && <p className="font-bold">{title}</p>}
        <div className={title ? 'mt-0.5' : undefined}>{children}</div>
      </div>
    </div>
  )
}
