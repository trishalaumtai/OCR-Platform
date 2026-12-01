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
      <legend className="text-sm font-semibold text-slate-900">
        What do you need from this document?
      </legend>
      <div className="mt-3 space-y-2">
        {goals.map((goal) => {
          const Icon = GOAL_ICONS[goal.id] ?? FileText
          const selected = goal.id === value
          return (
            <label
              key={goal.id}
              className={`relative flex cursor-pointer gap-3 rounded-lg border px-3 py-2.5 transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-blue-500/40 ${
                selected
                  ? 'border-blue-500 bg-blue-50/60'
                  : 'border-slate-200 bg-white hover:border-slate-300'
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
              <Icon
                className={`mt-0.5 size-5 shrink-0 ${selected ? 'text-blue-600' : 'text-slate-400'}`}
                aria-hidden
              />
              <span className="min-w-0">
                <span className="flex items-center gap-2 text-sm font-medium text-slate-900">
                  {goal.label}
                  {goal.id === recommended && (
                    <span className="rounded bg-blue-100 px-1.5 py-0.5 text-[11px] font-medium text-blue-800">
                      Recommended
                    </span>
                  )}
                </span>
                <span className="mt-0.5 block text-xs text-slate-600">{goal.description}</span>
              </span>
            </label>
          )
        })}
      </div>
    </fieldset>
  )
}
