import { CircleAlert, CircleCheck, CircleMinus } from 'lucide-react'
import type { PageQuality } from '../../types/ocr'
import { QUALITY_LABELS } from '../../utils/plainLanguage'

const STYLES: Record<PageQuality, { className: string; icon: typeof CircleCheck }> = {
  ok: { className: 'text-emerald-700', icon: CircleCheck },
  review: { className: 'border-orange-300 bg-orange-50 text-orange-900 border', icon: CircleAlert },
  empty: { className: 'border-stone-300 bg-stone-100 text-stone-700 border', icon: CircleMinus },
}

export function QualityBadge({ quality }: { quality: PageQuality }) {
  const { className, icon: Icon } = STYLES[quality]
  const { label, hint } = QUALITY_LABELS[quality]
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
