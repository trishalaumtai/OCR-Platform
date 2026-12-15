import { Info, SlidersHorizontal } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  ExpertOverrides,
  GoalInfo,
  OcrCapabilities,
  OcrEngine,
  OcrMode,
} from '../../types/ocr'
import type { PreviewKind } from '../../utils/fileValidation'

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
  'mt-1 block w-full rounded-input border border-line bg-paper px-3.5 py-2.5 text-sm text-ink focus:border-bronze focus:ring-2 focus:ring-bronze/20 focus:outline-none disabled:bg-cream disabled:text-muted'

/** Translation keys (upload.advanced.*) for the two picture options. */
const PICTURE_OPTIONS = {
  describe_pictures: 'describePictures',
  include_crops: 'includeCrops',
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
  const { t } = useTranslation()
  const set = <K extends keyof ExpertOverrides>(key: K, next: ExpertOverrides[K] | '') =>
    onChange({ ...value, [key]: next === '' ? undefined : next })
  const changed = Object.values(value).filter((v) => v !== undefined).length

  return (
    <details className="group card">
      <summary className="flex cursor-pointer items-center gap-2 rounded-card px-4 py-3 text-sm font-bold text-ink select-none">
        <SlidersHorizontal className="size-4 text-bronze" aria-hidden />
        {t('upload.advanced.title')}
        {changed > 0 && (
          <span className="rounded-full bg-pastel-sand px-2.5 py-0.5 text-[11px] font-bold text-sand-ink">
            {t('upload.advanced.changed', { count: changed })}
          </span>
        )}
        <span className="ml-auto text-xs font-medium text-body group-open:hidden">
          {t('common.optional')}
        </span>
      </summary>

      <fieldset disabled={disabled} className="space-y-4 border-t border-line-soft px-4 py-4">
        <p className="text-xs text-body">{t('upload.advanced.intro')}</p>

        <Field
          label={t('upload.advanced.readingMode')}
          hint={
            value.mode
              ? t(`upload.advanced.modes.${value.mode}.hint`)
              : t('upload.advanced.serviceDecides')
          }
          note={fileKind === 'image' ? t('upload.advanced.imagesNote') : undefined}
        >
          <select
            className={selectClass}
            value={value.mode ?? ''}
            onChange={(e) => set('mode', e.target.value as OcrMode | '')}
          >
            <option value="">{t('common.default')}</option>
            {capabilities.modes.map((mode) => (
              <option key={mode} value={mode}>
                {t(`upload.advanced.modes.${mode}.label`, { defaultValue: mode })}
              </option>
            ))}
          </select>
        </Field>

        <Field
          label={t('upload.advanced.engine')}
          hint={
            value.engine
              ? t(`upload.advanced.engines.${value.engine}`)
              : t('upload.advanced.serviceDecides')
          }
          note={value.mode === 'text_layer' ? t('upload.advanced.textLayerNote') : undefined}
        >
          <select
            className={selectClass}
            value={value.engine ?? ''}
            onChange={(e) => set('engine', e.target.value as OcrEngine | '')}
          >
            <option value="">{t('common.default')}</option>
            {capabilities.engines.map((engine) => (
              <option key={engine} value={engine}>
                {/* Engine IDs are names, not words: only "auto" is translated. */}
                {engine === 'auto' ? t('common.auto') : engine}
              </option>
            ))}
          </select>
        </Field>

        {(['describe_pictures', 'include_crops'] as const).map((key) => (
          <Field
            key={key}
            label={t(`upload.advanced.${PICTURE_OPTIONS[key]}.label`)}
            hint={t(`upload.advanced.${PICTURE_OPTIONS[key]}.hint`)}
          >
            <select
              className={selectClass}
              value={value[key] === undefined ? '' : String(value[key])}
              onChange={(e) => set(key, e.target.value === '' ? '' : e.target.value === 'true')}
            >
              <option value="">
                {t('upload.advanced.defaultFor', {
                  state: goal[key] ? t('common.on') : t('common.off'),
                })}
              </option>
              <option value="true">{t('common.onTitle')}</option>
              <option value="false">{t('common.offTitle')}</option>
            </select>
          </Field>
        ))}

        {changed > 0 && (
          <button
            type="button"
            onClick={() => onChange({})}
            className="text-xs font-bold text-bronze hover:text-ink hover:underline"
          >
            {t('upload.advanced.reset')}
          </button>
        )}

        <p className="flex gap-1.5 border-t border-line-soft pt-3 text-xs text-body">
          <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {t('upload.advanced.preprocessingNote')}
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
    <label className="block text-xs font-bold text-body">
      {label}
      {children}
      <span className="mt-1 block font-medium text-muted">{hint}</span>
      {note && <span className="mt-0.5 block font-medium text-butter-ink">{note}</span>}
    </label>
  )
}
