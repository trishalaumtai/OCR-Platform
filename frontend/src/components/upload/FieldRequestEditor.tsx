import { Plus, X } from 'lucide-react'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { translate, type Message } from '../../i18n/i18n'
import {
  FIELD_CATEGORIES,
  MAX_CUSTOM_FIELD_CHARS,
  MAX_CUSTOM_FIELDS,
  type FieldCategory,
  type FieldRequest,
} from '../../types/ocr'
import { addCustomField } from '../../utils/fields'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

/**
 * "Document type" and "Your own fields" for key information: used on the upload page (single and
 * batch) and in the Key information view ("Extract again"). Fields are added as chips (Enter or
 * Add) and removed with their × button; at most 20, each up to 60 characters.
 */
export function FieldRequestEditor({
  value,
  onChange,
  disabled,
}: {
  value: FieldRequest
  onChange: (value: FieldRequest) => void
  disabled?: boolean
}) {
  const { t } = useTranslation()
  const id = useId()
  const [draft, setDraft] = useState('')
  const [problem, setProblem] = useState<Message | null>(null)
  const full = value.custom_fields.length >= MAX_CUSTOM_FIELDS

  function add() {
    const outcome = addCustomField(value.custom_fields, draft)
    if (outcome.problem) {
      setProblem(outcome.problem)
      return
    }
    setProblem(null)
    setDraft('')
    onChange({ ...value, custom_fields: outcome.fields })
  }

  return (
    <div className="min-w-0 space-y-3" data-testid="field-request">
      <div className="space-y-1">
        <label htmlFor={`${id}-category`} className="text-xs font-bold text-body">
          {t('keyInfo.categoryLabel')}
        </label>
        <select
          id={`${id}-category`}
          value={value.category}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, category: e.target.value as FieldCategory })}
          aria-describedby={`${id}-category-hint`}
          className="block w-full max-w-xs rounded-full border border-line bg-surface px-3.5 py-2 text-sm font-medium text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze disabled:bg-cream disabled:text-muted"
        >
          {FIELD_CATEGORIES.map((category) => (
            <option key={category} value={category}>
              {t(`keyInfo.categories.${category}`)}
            </option>
          ))}
        </select>
        <p id={`${id}-category-hint`} className="text-xs text-body">
          {t(`keyInfo.categoryHints.${value.category}`)}
        </p>
      </div>

      <div className="space-y-1">
        <label htmlFor={`${id}-custom`} className="text-xs font-bold text-body">
          {t('keyInfo.custom.label')}
        </label>
        <div className="flex min-w-0 gap-2">
          <input
            id={`${id}-custom`}
            type="text"
            value={draft}
            disabled={disabled || full}
            maxLength={MAX_CUSTOM_FIELD_CHARS}
            placeholder={t('keyInfo.custom.placeholder')}
            aria-describedby={`${id}-custom-hint`}
            aria-invalid={problem !== null}
            onChange={(e) => {
              setDraft(e.target.value)
              setProblem(null)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault()
                add()
              }
            }}
            className="block min-w-0 flex-1 rounded-full border border-line bg-surface px-3.5 py-2 text-sm text-ink outline-none placeholder:text-muted focus:border-bronze focus:ring-2 focus:ring-bronze/20 disabled:bg-cream disabled:text-muted"
          />
          <button
            type="button"
            onClick={add}
            disabled={disabled || full || !draft.trim()}
            className={`${SECONDARY_BUTTON} shrink-0 px-3`}
          >
            <Plus className="size-3.5" aria-hidden /> {t('keyInfo.custom.add')}
          </button>
        </div>
        <p id={`${id}-custom-hint`} className="text-xs text-body">
          {t('keyInfo.custom.hint', {
            count: value.custom_fields.length,
            max: MAX_CUSTOM_FIELDS,
            chars: MAX_CUSTOM_FIELD_CHARS,
          })}
        </p>
        {problem && (
          <p className="text-xs font-bold text-rose-ink" role="alert">
            {translate(t, problem)}
          </p>
        )}
        {value.category === 'custom' && value.custom_fields.length === 0 && (
          <p className="text-xs font-bold text-butter-ink">{t('keyInfo.custom.needOne')}</p>
        )}
        {value.custom_fields.length > 0 && (
          <ul className="flex flex-wrap gap-1.5 pt-1" aria-label={t('keyInfo.custom.listLabel')}>
            {value.custom_fields.map((label) => (
              <li
                key={label}
                className="inline-flex max-w-full items-center gap-1 rounded-full border border-line bg-pastel-sand py-0.5 pr-1 pl-2.5 text-xs font-bold text-sand-ink"
              >
                <span className="truncate">{label}</span>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() =>
                    onChange({
                      ...value,
                      custom_fields: value.custom_fields.filter((f) => f !== label),
                    })
                  }
                  aria-label={t('keyInfo.custom.remove', { name: label })}
                  title={t('keyInfo.custom.remove', { name: label })}
                  className="rounded-full p-0.5 hover:bg-surface disabled:opacity-50"
                >
                  <X className="size-3" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
