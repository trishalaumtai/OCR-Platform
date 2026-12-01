import { Info, SlidersHorizontal } from 'lucide-react'
import type { ReactNode } from 'react'
import type {
  ExpertOverrides,
  GoalInfo,
  OcrCapabilities,
  OcrEngine,
  OcrMode,
} from '../../types/ocr'
import type { PreviewKind } from '../../utils/fileValidation'
import { ENGINE_LABELS, MODE_LABELS } from '../../utils/format'

interface ExpertOptionsPanelProps {
  capabilities: OcrCapabilities
  value: ExpertOverrides
  onChange: (value: ExpertOverrides) => void
  /** The goal currently selected; its picture options are the defaults shown here. */
  goal: GoalInfo
  /** Kind of the selected file, to explain which options apply to it. */
  fileKind: PreviewKind | null
  disabled?: boolean
}

const selectClass =
  'mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500'

const PICTURE_OPTIONS = {
  describe_pictures: {
    label: 'Describe pictures',
    hint: 'Writes a short description of each picture. Adds about 2 seconds per picture.',
  },
  include_crops: {
    label: 'Save picture images',
    hint: 'Keeps each picture as a separate image so exports can include it.',
  },
} as const

/**
 * "Advanced settings": the OCR service's own options (CONTRACT.md §2.1), for testing.
 *
 * Shown only when the backend enables them (in development by default, or EXPERT_MODE=true).
 * Every control starts at "Default", which sends nothing: the goal decides the picture
 * options and the OCR service decides mode and engine. Only changed values are sent.
 */
export function ExpertOptionsPanel({
  capabilities,
  value,
  onChange,
  goal,
  fileKind,
  disabled,
}: ExpertOptionsPanelProps) {
  const set = <K extends keyof ExpertOverrides>(key: K, next: ExpertOverrides[K] | '') =>
    onChange({ ...value, [key]: next === '' ? undefined : next })
  const changed = Object.values(value).filter((v) => v !== undefined).length

  return (
    <details className="group rounded-lg border border-slate-200 bg-white">
      <summary className="flex cursor-pointer items-center gap-2 px-4 py-2.5 text-sm font-medium text-slate-800 select-none">
        <SlidersHorizontal className="size-4 text-slate-500" aria-hidden />
        Advanced settings
        {changed > 0 && (
          <span className="rounded bg-blue-100 px-1.5 py-0.5 text-[11px] font-medium text-blue-800">
            {changed} changed
          </span>
        )}
        <span className="ml-auto text-xs font-normal text-slate-500 group-open:hidden">
          Optional
        </span>
      </summary>

      <fieldset disabled={disabled} className="space-y-4 border-t border-slate-200 px-4 py-3">
        <p className="text-xs text-slate-600">
          Leave these on <em>Default</em> unless you are testing the OCR service. Only the values
          you change are sent.
        </p>

        <Field
          label="Reading mode"
          hint={
            value.mode ? MODE_LABELS[value.mode].hint : 'The OCR service decides (normally Auto).'
          }
          note={
            fileKind === 'image' ? 'Only affects PDFs. Images are always read visually.' : undefined
          }
        >
          <select
            className={selectClass}
            value={value.mode ?? ''}
            onChange={(e) => set('mode', e.target.value as OcrMode | '')}
          >
            <option value="">Default</option>
            {capabilities.modes.map((mode) => (
              <option key={mode} value={mode}>
                {MODE_LABELS[mode]?.label ?? mode}
              </option>
            ))}
          </select>
        </Field>

        <Field
          label="Recognition engine"
          hint={
            value.engine
              ? ENGINE_LABELS[value.engine].hint
              : 'The OCR service decides (normally Auto).'
          }
          note={
            value.mode === 'text_layer'
              ? 'With "Text layer only", PDF pages that have embedded text skip the engine entirely.'
              : undefined
          }
        >
          <select
            className={selectClass}
            value={value.engine ?? ''}
            onChange={(e) => set('engine', e.target.value as OcrEngine | '')}
          >
            <option value="">Default</option>
            {capabilities.engines.map((engine) => (
              <option key={engine} value={engine}>
                {ENGINE_LABELS[engine]?.label ?? engine}
              </option>
            ))}
          </select>
        </Field>

        {(['describe_pictures', 'include_crops'] as const).map((key) => (
          <Field key={key} label={PICTURE_OPTIONS[key].label} hint={PICTURE_OPTIONS[key].hint}>
            <select
              className={selectClass}
              value={value[key] === undefined ? '' : String(value[key])}
              onChange={(e) => set(key, e.target.value === '' ? '' : e.target.value === 'true')}
            >
              <option value="">
                Default for {goal.label} ({goal[key] ? 'on' : 'off'})
              </option>
              <option value="true">On</option>
              <option value="false">Off</option>
            </select>
          </Field>
        ))}

        {changed > 0 && (
          <button
            type="button"
            onClick={() => onChange({})}
            className="text-xs font-medium text-blue-700 hover:underline"
          >
            Reset all to default
          </button>
        )}

        <p className="flex gap-1.5 border-t border-slate-100 pt-3 text-xs text-slate-500">
          <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          Image clean-up (preprocessing) and result correction (post-processing) are handled by the
          OCR service and have no settings here yet.
        </p>
      </fieldset>
    </details>
  )
}

function Field({
  label,
  hint,
  note,
  children,
}: {
  label: string
  hint: string
  note?: string
  children: ReactNode
}) {
  return (
    <label className="block text-xs font-medium text-slate-700">
      {label}
      {children}
      <span className="mt-1 block font-normal text-slate-500">{hint}</span>
      {note && <span className="mt-0.5 block font-normal text-amber-800">{note}</span>}
    </label>
  )
}
