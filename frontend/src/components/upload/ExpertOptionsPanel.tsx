import { Wrench } from 'lucide-react'
import type { ExpertOverrides, OcrCapabilities, OcrEngine, OcrMode } from '../../types/ocr'
import { ENGINE_LABELS, MODE_LABELS } from '../../utils/format'

interface ExpertOptionsPanelProps {
  capabilities: OcrCapabilities
  value: ExpertOverrides
  onChange: (value: ExpertOverrides) => void
  disabled?: boolean
}

const selectClass =
  'mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 focus:outline-none'

/**
 * Low-level OCR options for testing. Only rendered when the backend has EXPERT_MODE=true.
 * "Use default" sends nothing, so the goal (or the OCR service) decides.
 */
export function ExpertOptionsPanel({
  capabilities,
  value,
  onChange,
  disabled,
}: ExpertOptionsPanelProps) {
  const set = <K extends keyof ExpertOverrides>(key: K, next: ExpertOverrides[K] | '') =>
    onChange({ ...value, [key]: next === '' ? undefined : next })
  const boolValue = (v: boolean | undefined) => (v === undefined ? '' : String(v))

  return (
    <details className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-2">
      <summary className="flex cursor-pointer items-center gap-2 text-sm font-medium text-slate-700 select-none">
        <Wrench className="size-4" aria-hidden /> Expert settings
      </summary>
      <fieldset disabled={disabled} className="mt-3 grid gap-3 pb-1">
        <label className="block text-xs font-medium text-slate-700">
          Mode
          <select
            className={selectClass}
            value={value.mode ?? ''}
            onChange={(e) => set('mode', e.target.value as OcrMode | '')}
          >
            <option value="">Use default (service decides)</option>
            {capabilities.modes.map((mode) => (
              <option key={mode} value={mode}>
                {MODE_LABELS[mode]?.label ?? mode}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-xs font-medium text-slate-700">
          Engine
          <select
            className={selectClass}
            value={value.engine ?? ''}
            onChange={(e) => set('engine', e.target.value as OcrEngine | '')}
          >
            <option value="">Use default (service decides)</option>
            {capabilities.engines.map((engine) => (
              <option key={engine} value={engine}>
                {ENGINE_LABELS[engine]?.label ?? engine}
              </option>
            ))}
          </select>
        </label>
        {(['describe_pictures', 'include_crops'] as const).map((key) => (
          <label key={key} className="block text-xs font-medium text-slate-700">
            {key === 'describe_pictures' ? 'Describe pictures' : 'Picture crops'}
            <select
              className={selectClass}
              value={boolValue(value[key])}
              onChange={(e) => set(key, e.target.value === '' ? '' : e.target.value === 'true')}
            >
              <option value="">Use goal default</option>
              <option value="true">On</option>
              <option value="false">Off</option>
            </select>
          </label>
        ))}
      </fieldset>
    </details>
  )
}
