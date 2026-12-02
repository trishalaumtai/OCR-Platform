import { Accessibility, FileText, Sheet, Type, type LucideIcon } from 'lucide-react'
import type { ExtractionGoal, GoalInfo } from '../../types/ocr'

const GOAL_ICONS: Record<ExtractionGoal, LucideIcon> = {
  editable_copy: FileText,
  text_only: Type,
  tables: Sheet,
  accessible: Accessibility,
}

interface GoalPickerProps {
  goals: GoalInfo[]
  value: ExtractionGoal
  recommended: ExtractionGoal
  onChange: (goal: ExtractionGoal) => void
  disabled?: boolean
}

/** "What do you need from this document?" as a set of radio cards. */
export function GoalPicker({ goals, value, recommended, onChange, disabled }: GoalPickerProps) {
  return (
    <fieldset disabled={disabled}>
      <legend className="text-base font-bold tracking-tight text-stone-800">
        What do you need from this document?
      </legend>
      <div className="mt-4 space-y-2.5">
        {goals.map((goal) => {
          const Icon = GOAL_ICONS[goal.id] ?? FileText
          const selected = goal.id === value
          return (
            <label
              key={goal.id}
              className={`has-[:focus-visible]:ring-brand-500/40 relative flex cursor-pointer items-center gap-3 rounded-2xl border-2 p-3 transition has-[:focus-visible]:ring-2 ${
                selected
                  ? 'border-brand-500 bg-brand-50 shadow-brand-500/15 shadow-md'
                  : 'hover:border-brand-200 hover:bg-brand-50/40 border-stone-100 bg-white'
              }`}
            >
              <input
                type="radio"
                name="goal"
                value={goal.id}
                checked={selected}
                onChange={() => onChange(goal.id)}
                className="sr-only"
              />
              <span
                className={`flex size-11 shrink-0 items-center justify-center rounded-xl transition ${
                  selected
                    ? 'from-brand-300 to-brand-500 shadow-brand-500/30 text-brand-950 bg-linear-to-br shadow-md'
                    : 'bg-brand-50 text-brand-700'
                }`}
              >
                <Icon className="size-5" aria-hidden />
              </span>
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-bold text-stone-800">
                  {goal.label}
                  {goal.id === recommended && (
                    <span className="bg-brand-100 text-brand-800 rounded-full px-2 py-0.5 text-[11px] font-semibold">
                      Recommended
                    </span>
                  )}
                </span>
                <span className="mt-0.5 block text-xs text-stone-600">{goal.description}</span>
              </span>
            </label>
          )
        })}
      </div>
    </fieldset>
  )
}
