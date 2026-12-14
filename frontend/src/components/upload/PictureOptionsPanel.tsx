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
      className="group rounded-2xl border border-stone-200 bg-white"
      data-testid="picture-options"
    >
      <summary className="focus-visible:outline-brand-500 flex cursor-pointer items-center gap-2 rounded-2xl px-4 py-2.5 text-sm font-semibold text-stone-800 select-none focus-visible:outline-2">
        <ImagePlus className="size-4 text-stone-500" aria-hidden />
        {t('upload.pictures.title')}
        {ticked > 0 && (
          <span className="bg-brand-100 text-brand-800 rounded px-1.5 py-0.5 text-[11px] font-medium">
            {t('upload.pictures.chosen', { count: ticked })}
          </span>
        )}
        <span className="ml-auto text-xs font-normal text-stone-500 group-open:hidden">
          {t('common.optional')}
        </span>
      </summary>
      <fieldset disabled={disabled} className="space-y-3 border-t border-stone-100 px-4 py-3">
        <legend className="sr-only">{t('upload.pictures.title')}</legend>
        {OPTIONS.map(({ key, text }) => (
          <div key={key} className="flex items-start gap-2.5">
            <input
              id={`${id}-${key}`}
              type="checkbox"
              checked={value[key]}
              onChange={(event) => onChange({ ...value, [key]: event.target.checked })}
              aria-describedby={`${id}-${key}-hint`}
              className="accent-brand-600 mt-0.5 size-4 shrink-0 cursor-pointer"
              data-option={key}
            />
            <div className="min-w-0">
              <label
                htmlFor={`${id}-${key}`}
                className="cursor-pointer text-sm font-semibold text-stone-800"
              >
                {t(`upload.pictures.${text}.label`)}
              </label>
              <p id={`${id}-${key}-hint`} className="text-xs text-stone-600">
                {t(`upload.pictures.${text}.hint`)}
              </p>
            </div>
          </div>
        ))}
      </fieldset>
    </details>
  )
}
