import { ImagePlus } from 'lucide-react'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import type { PictureOptions } from '../../types/ocr'

interface PictureOptionsPanelProps {
  value: PictureOptions
  onChange: (value: PictureOptions) => void
  disabled?: boolean
}

const OPTIONS = [
  { key: 'extract_pictures', text: 'extractPictures' },
  { key: 'describe_pictures', text: 'describePictures' },
] as const

/**
 * "Additional options": save the pictures, and describe them in words. Collapsed by default, both
 * unticked; they add to what the goal already does (they never turn anything off). Shown only for
 * goals that offer them (`GoalInfo.picture_options`). Formulas and forms are always read, so there
 * is nothing to choose for them here.
 */
export function PictureOptionsPanel({ value, onChange, disabled }: PictureOptionsPanelProps) {
  const { t } = useTranslation()
  const id = useId()
  const ticked = OPTIONS.filter(({ key }) => value[key]).length
  return (
    <details
      className="group rounded-panel border-lilac-mid/30 bg-wash-lilac shadow-soft-sm border"
      data-testid="picture-options"
    >
      <summary className="rounded-panel text-ink focus-visible:outline-bronze-strong flex cursor-pointer items-center gap-2 px-4 py-3 text-sm font-bold select-none focus-visible:outline-2 focus-visible:outline-offset-2">
        <span className="bg-surface/80 text-lilac-ink ring-lilac-mid/50 flex size-6 items-center justify-center rounded-[8px] ring-1">
          <ImagePlus className="size-4" aria-hidden />
        </span>
        {t('upload.pictures.title')}
        {ticked > 0 && (
          <span className="bg-pastel-lilac text-lilac-ink ring-lilac-mid/50 rounded-full px-2.5 py-0.5 text-[11px] font-bold ring-1">
            {t('upload.pictures.chosen', { count: ticked })}
          </span>
        )}
        <span className="text-body ml-auto text-xs font-medium group-open:hidden">
          {t('common.optional')}
        </span>
      </summary>
      <fieldset disabled={disabled} className="border-line-soft space-y-3 border-t px-4 py-4">
        <legend className="sr-only">{t('upload.pictures.title')}</legend>
        {OPTIONS.map(({ key, text }) => (
          <div key={key} className="flex items-start gap-2.5">
            <input
              id={`${id}-${key}`}
              type="checkbox"
              checked={value[key]}
              onChange={(event) => onChange({ ...value, [key]: event.target.checked })}
              aria-describedby={`${id}-${key}-hint`}
              className="accent-amber mt-0.5 size-4 shrink-0 cursor-pointer"
              data-option={key}
            />
            <div className="min-w-0">
              <label htmlFor={`${id}-${key}`} className="text-ink cursor-pointer text-sm font-bold">
                {t(`upload.pictures.${text}.label`)}
              </label>
              <p id={`${id}-${key}-hint`} className="text-body text-xs">
                {t(`upload.pictures.${text}.hint`)}
              </p>
            </div>
          </div>
        ))}
      </fieldset>
    </details>
  )
}
