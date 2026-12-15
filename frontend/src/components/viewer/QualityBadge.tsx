import { CircleAlert, CircleCheck, CircleMinus } from 'lucide-react'
import type { PageQuality } from '../../types/ocr'
import { useTranslation } from 'react-i18next'

const STYLES: Record<PageQuality, { className: string; icon: typeof CircleCheck }> = {
  ok: { className: 'bg-pastel-sage text-sage-ink', icon: CircleCheck },
  review: { className: 'bg-pastel-butter text-butter-ink', icon: CircleAlert },
  empty: { className: 'bg-line-soft text-body', icon: CircleMinus },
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
    >
      <Icon className="size-3.5" aria-hidden />
      {label}
    </span>
  )
}
