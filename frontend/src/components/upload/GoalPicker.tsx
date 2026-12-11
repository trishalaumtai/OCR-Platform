import {
  Accessibility,
  FilePen,
  FileSearch,
  ScanText,
  Sheet,
  TextCursorInput,
  type LucideIcon,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { backendText, goalLabel } from '../../i18n/i18n'
import type { ExtractionGoal, FieldRequest, GoalInfo } from '../../types/ocr'
import { goalAvailable, orderGoals, suggestedFormats } from '../../utils/exportOptions'
import { FieldRequestEditor } from './FieldRequestEditor'

const GOAL_ICONS: Record<ExtractionGoal, LucideIcon> = {
  editable_copy: FilePen,
  text_only: TextCursorInput,
  searchable_pdf: FileSearch,
  tables: Sheet,
  key_information: ScanText,
  accessible: Accessibility,
}

interface GoalPickerProps {
  goals: GoalInfo[]
  value: ExtractionGoal
  recommended: ExtractionGoal
  onChange: (goal: ExtractionGoal) => void
  disabled?: boolean
  /** key_information: the document type and custom fields, shown when that goal is chosen. */
  fieldRequest?: FieldRequest
  onFieldRequestChange?: (value: FieldRequest) => void
}

/**
 * "What would you like to do with your document?" as a group of radio cards. The goals and their
 * wording come from the backend; in Bahasa Melayu they are shown in a translation keyed by goal
 * id. A goal the backend marks unavailable is shown with "Coming soon" but cannot be chosen (its
 * radio is disabled, so the arrow keys skip it).
 *
 * The cards sit in a grid sized by the space the picker has (a container query): one column in the
 * narrow settings column, two or three when it spans the page.
 */
export function GoalPicker({
  goals,
  value,
  recommended,
  onChange,
  disabled,
  fieldRequest,
  onFieldRequestChange,
}: GoalPickerProps) {
  const { t, i18n } = useTranslation()
  return (
    <fieldset disabled={disabled} className="@container min-w-0">
      <legend className="text-base font-bold tracking-tight text-stone-800">
        {t('upload.goalLegend')}
      </legend>
      <p className="mt-1 text-xs text-stone-600">{t('upload.goalSubtitle')}</p>
      <div className="mt-4 grid gap-2.5 @md:grid-cols-2 @2xl:grid-cols-3">
        {orderGoals(goals).map((goal) => {
          const Icon = GOAL_ICONS[goal.id] ?? FilePen
          const available = goalAvailable(goal)
          const selected = available && goal.id === value
          const descriptionId = `goal-${goal.id}-description`
          const formats = suggestedFormats(t, goal.export_formats ?? [])
          return (
            <label
              key={goal.id}
              data-goal={goal.id}
              className={`relative flex min-w-0 items-start gap-3 rounded-2xl border-2 p-3 transition ${
                !available
                  ? 'cursor-not-allowed border-dashed border-stone-200 bg-stone-50'
                  : selected
                    ? 'border-brand-500 bg-brand-50 shadow-brand-500/15 has-[:focus-visible]:ring-brand-500/40 cursor-pointer shadow-md has-[:focus-visible]:ring-2'
                    : 'hover:border-brand-200 hover:bg-brand-50/40 has-[:focus-visible]:ring-brand-500/40 cursor-pointer border-stone-100 bg-white has-[:focus-visible]:ring-2'
              }`}
            >
              <input
                type="radio"
                name="goal"
                value={goal.id}
                checked={selected}
                disabled={!available}
                aria-disabled={!available || undefined}
                aria-describedby={descriptionId}
                onChange={() => available && onChange(goal.id)}
                className="sr-only"
              />
              <span
                className={`flex size-11 shrink-0 items-center justify-center rounded-xl transition ${
                  !available
                    ? 'bg-stone-100 text-stone-500'
                    : selected
                      ? 'from-brand-300 to-brand-500 shadow-brand-500/30 text-brand-950 bg-linear-to-br shadow-md'
                      : 'bg-brand-50 text-brand-700'
                }`}
              >
                <Icon className="size-5" aria-hidden />
              </span>
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-bold text-stone-800">
                  {goalLabel(t, i18n.language, goal)}
                  {available && goal.id === recommended && (
                    <span className="bg-brand-100 text-brand-800 rounded-full px-2 py-0.5 text-[11px] font-semibold">
                      {t('common.recommended')}
                    </span>
                  )}
                  {!available && (
                    <span className="rounded-full bg-stone-200 px-2 py-0.5 text-[11px] font-semibold text-stone-700">
                      {t('upload.goalComingSoon')}
                    </span>
                  )}
                </span>
                <span id={descriptionId} className="mt-0.5 block text-xs text-stone-600">
                  {backendText(t, i18n.language, `goals.${goal.id}.description`, goal.description)}
                  {!available && (
                    <span className="mt-1 block font-medium text-stone-700">
                      {t('upload.goalUnavailable')}
                    </span>
                  )}
                  {formats && (
                    <span className="mt-1 block text-[11px] font-medium text-stone-500">
                      {t('upload.goalFormats', { formats })}
                    </span>
                  )}
                </span>
              </span>
            </label>
          )
        })}
      </div>
      {value === 'key_information' &&
        fieldRequest &&
        onFieldRequestChange &&
        goals.some((goal) => goal.id === 'key_information' && goalAvailable(goal)) && (
          <div className="border-brand-100 bg-brand-50/40 mt-4 rounded-2xl border p-4">
            <p className="mb-3 text-sm font-bold text-stone-800">{t('keyInfo.uploadTitle')}</p>
            <FieldRequestEditor
              value={fieldRequest}
              onChange={onFieldRequestChange}
              disabled={disabled}
            />
          </div>
        )}
    </fieldset>
  )
}
