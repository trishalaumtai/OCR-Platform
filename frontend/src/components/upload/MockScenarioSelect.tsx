import { useTranslation } from 'react-i18next'
import type { MockScenario, MockScenarioInfo } from '../../types/ocr'

interface MockScenarioSelectProps {
  scenarios: MockScenarioInfo[]
  value: MockScenario
  onChange: (value: MockScenario) => void
  disabled?: boolean
}

/**
 * Developer tool: choose which predefined result mock mode returns. The backend lists scenarios only
 * in mock mode with APP_ENV=development. Scenario names stay in English (developer-only wording).
 */
export function MockScenarioSelect({
  scenarios,
  value,
  onChange,
  disabled,
}: MockScenarioSelectProps) {
  const { t } = useTranslation()
  const selected = scenarios.find((s) => s.id === value)
  return (
    <label className="block rounded-2xl border border-dashed border-violet-300 bg-violet-50/70 px-4 py-3">
      <span className="text-xs font-semibold tracking-wide text-violet-900 uppercase">
        {t('upload.mockScenario.title')}
      </span>
      <span className="mt-0.5 block text-xs text-violet-900/80">
        {t('upload.mockScenario.intro')}
      </span>
      <select
        className="mt-1 block w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as MockScenario)}
      >
        {scenarios.map((scenario) => (
          <option key={scenario.id} value={scenario.id}>
            {scenario.label}
          </option>
        ))}
      </select>
      {selected && (
        <span className="mt-1 block text-xs text-violet-900/80">{selected.description}</span>
      )}
    </label>
  )
}
