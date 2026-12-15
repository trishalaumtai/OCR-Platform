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

/** Each goal card owns a pastel, so the choice reads as four (or six) distinct options. */
const GOAL_TONES: Record<ExtractionGoal, { selected: string; icon: string; iconSelected: string }> =
  {
    editable_copy: {
      selected: 'border-peach-mid/80 bg-pastel-peach/55 shadow-soft-sm',
      icon: 'bg-pastel-peach text-peach-ink',
      iconSelected: 'bg-pastel-apricot text-apricot-ink ring-1 ring-peach-mid/60',
    },
    text_only: {
      selected: 'border-sky-mid/80 bg-pastel-sky/60 shadow-soft-sm',
      icon: 'bg-pastel-sky text-sky-ink',
      iconSelected: 'bg-pastel-sky text-sky-ink ring-1 ring-sky-mid/60',
    },
    searchable_pdf: {
      selected: 'border-mint-mid/80 bg-pastel-mint/60 shadow-soft-sm',
      icon: 'bg-pastel-mint text-mint-ink',
      iconSelected: 'bg-pastel-mint text-mint-ink ring-1 ring-mint-mid/60',
    },
    tables: {
      selected: 'border-sage-mid/80 bg-pastel-sage/65 shadow-soft-sm',
      icon: 'bg-pastel-sage text-sage-ink',
      iconSelected: 'bg-pastel-sage text-sage-ink ring-1 ring-sage-mid/60',
    },
    key_information: {
      selected: 'border-butter-mid/90 bg-pastel-butter/65 shadow-soft-sm',
      icon: 'bg-pastel-butter text-butter-ink',
      iconSelected: 'bg-pastel-butter text-butter-ink ring-1 ring-butter-mid/70',
    },
    accessible: {
      selected: 'border-lilac-mid/80 bg-pastel-lilac/60 shadow-soft-sm',
      icon: 'bg-pastel-lilac text-lilac-ink',
      iconSelected: 'bg-pastel-periwinkle text-periwinkle-ink ring-1 ring-lilac-mid/60',
    },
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
      <legend className="text-base font-bold tracking-tight text-ink">
        {t('upload.goalLegend')}
      </legend>
      <p className="mt-1 text-xs text-body">{t('upload.goalSubtitle')}</p>
      <div className="mt-4 grid gap-2.5 @md:grid-cols-2 @2xl:grid-cols-3">
        {orderGoals(goals).map((goal) => {
          const Icon = GOAL_ICONS[goal.id] ?? FilePen
          const available = goalAvailable(goal)
          const selected = available && goal.id === value
          const descriptionId = `goal-${goal.id}-description`
          const formats = suggestedFormats(t, goal.export_formats ?? [])
          const tone = GOAL_TONES[goal.id] ?? GOAL_TONES.editable_copy
          return (
            <label
              key={goal.id}
              data-goal={goal.id}
              className={`relative flex min-w-0 items-start gap-3 rounded-panel border-2 p-3.5 transition ${
                !available
                  ? 'cursor-not-allowed border-dashed border-line bg-cream/60'
                  : selected
                    ? `cursor-pointer ${tone.selected} has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-bronze/40`
                    : 'cursor-pointer border-line-soft bg-surface hover:border-peach-mid/60 hover:bg-cream/60 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-bronze/40'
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
                className={`flex size-11 shrink-0 items-center justify-center rounded-[14px] transition ${
                  !available
                    ? 'bg-line-soft text-muted'
                    : selected
                      ? `${tone.iconSelected} shadow-soft-sm`
                      : tone.icon
                }`}
              >
                <Icon className="size-5" aria-hidden />
              </span>
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-bold text-ink">
                  {goalLabel(t, i18n.language, goal)}
                  {available && goal.id === recommended && (
                    <span className="rounded-full bg-pastel-sage px-2 py-0.5 text-[11px] font-bold text-sage-ink">
                      {t('common.recommended')}
                    </span>
                  )}
                  {!available && (
                    <span className="rounded-full bg-line-soft px-2 py-0.5 text-[11px] font-bold text-body">
                      {t('upload.goalComingSoon')}
                    </span>
                  )}
                </span>
                <span id={descriptionId} className="mt-0.5 block text-xs text-body">
                  {backendText(t, i18n.language, `goals.${goal.id}.description`, goal.description)}
                  {!available && (
                    <span className="mt-1 block font-semibold text-body">
                      {t('upload.goalUnavailable')}
                    </span>
                  )}
                  {formats && (
                    <span className="mt-1 block text-[11px] font-medium text-body">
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
          <div className="mt-4 rounded-panel border border-butter-mid/60 bg-pastel-butter/30 p-4">
            <p className="mb-3 text-sm font-bold text-ink">{t('keyInfo.uploadTitle')}</p>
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
