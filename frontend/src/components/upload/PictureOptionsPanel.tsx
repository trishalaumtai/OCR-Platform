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
      className="group rounded-panel border border-lilac-mid/50 bg-linear-to-b from-pastel-lilac/30 to-surface shadow-soft-sm"
      data-testid="picture-options"
    >
      <summary className="flex cursor-pointer items-center gap-2 rounded-panel px-4 py-3 text-sm font-bold text-ink select-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze">
        <span className="flex size-6 items-center justify-center rounded-[8px] bg-surface/80 text-lilac-ink ring-1 ring-lilac-mid/50">
          <ImagePlus className="size-4" aria-hidden />
        </span>
        {t('upload.pictures.title')}
        {ticked > 0 && (
          <span className="rounded-full bg-pastel-lilac px-2.5 py-0.5 text-[11px] font-bold text-lilac-ink ring-1 ring-lilac-mid/50">
            {t('upload.pictures.chosen', { count: ticked })}
          </span>
        )}
        <span className="ml-auto text-xs font-medium text-body group-open:hidden">
          {t('common.optional')}
        </span>
      </summary>
      <fieldset disabled={disabled} className="space-y-3 border-t border-line-soft px-4 py-4">
        <legend className="sr-only">{t('upload.pictures.title')}</legend>
        {OPTIONS.map(({ key, text }) => (
          <div key={key} className="flex items-start gap-2.5">
            <input
              id={`${id}-${key}`}
              type="checkbox"
              checked={value[key]}
              onChange={(event) => onChange({ ...value, [key]: event.target.checked })}
              aria-describedby={`${id}-${key}-hint`}
              className="mt-0.5 size-4 shrink-0 cursor-pointer accent-bronze"
              data-option={key}
            />
            <div className="min-w-0">
              <label
                htmlFor={`${id}-${key}`}
                className="cursor-pointer text-sm font-bold text-ink"
              >
                {t(`upload.pictures.${text}.label`)}
              </label>
              <p id={`${id}-${key}-hint`} className="text-xs text-body">
                {t(`upload.pictures.${text}.hint`)}
              </p>
            </div>
          </div>
        ))}
      </fieldset>
    </details>
  )
}
