import { CircleAlert, CircleCheck, CircleMinus } from 'lucide-react'
import type { PageQuality } from '../../types/ocr'
import { useTranslation } from 'react-i18next'

const STYLES: Record<PageQuality, { className: string; icon: typeof CircleCheck }> = {
  ok: { className: 'text-emerald-700', icon: CircleCheck },
  review: { className: 'border-orange-300 bg-orange-50 text-orange-900 border', icon: CircleAlert },
  empty: { className: 'border-stone-300 bg-stone-100 text-stone-700 border', icon: CircleMinus },
}

export function QualityBadge({ quality }: { quality: PageQuality }) {
  const { className, icon: Icon } = STYLES[quality]
  const { t } = useTranslation()
  const label = t(`quality.${quality}.label`)
  const hint = t(`quality.${quality}.hint`)
  return (
    <span
      className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium ${className}`}
      title={hint}
    >
      <Icon className="size-3.5" aria-hidden />
      {label}
    </span>
  )
}
