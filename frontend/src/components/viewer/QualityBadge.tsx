import { CircleAlert, CircleCheck, CircleMinus } from 'lucide-react'
import type { PageQuality } from '../../types/ocr'
import { useTranslation } from 'react-i18next'

const STYLES: Record<PageQuality, { className: string; icon: typeof CircleCheck }> = {
  ok: { className: 'bg-pastel-sage text-sage-ink ring-1 ring-sage-mid/50', icon: CircleCheck },
  review: {
    className: 'bg-pastel-butter text-butter-ink ring-1 ring-butter-mid/60',
    icon: CircleAlert,
  },
  empty: { className: 'bg-cream text-body ring-1 ring-line', icon: CircleMinus },
}

export function QualityBadge({ quality }: { quality: PageQuality }) {
  const { className, icon: Icon } = STYLES[quality]
  const { t } = useTranslation()
  const label = t(`quality.${quality}.label`)
  const hint = t(`quality.${quality}.hint`)
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-bold ${className}`}
      title={hint}
      data-testid="quality-badge"
    >
      <Icon className="size-3.5" aria-hidden />
      {label}
    </span>
  )
}
