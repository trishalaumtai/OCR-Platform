import type { MockScenario, MockScenarioInfo } from '../../types/ocr'

interface MockScenarioSelectProps {
  scenarios: MockScenarioInfo[]
  value: MockScenario
  onChange: (value: MockScenario) => void
  disabled?: boolean
}

/** Developer tool: choose which predefined result mock mode returns. The backend lists scenarios only in mock mode with APP_ENV=development. */
export function MockScenarioSelect({
  scenarios,
  value,
  onChange,
  disabled,
}: MockScenarioSelectProps) {
  const selected = scenarios.find((s) => s.id === value)
  return (
    <label className="block rounded-lg border border-dashed border-amber-400 bg-amber-50/60 px-3 py-2.5">
      <span className="text-xs font-semibold tracking-wide text-amber-900 uppercase">
        Development only · mock scenario
      </span>
      <span className="mt-0.5 block text-xs text-amber-900/80">
        Choose which sample result to return. Mock results are predefined; they are not read from
        your document.
      </span>
      <select
        className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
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
        <span className="mt-1 block text-xs text-amber-900/80">{selected.description}</span>
      )}
    </label>
  )
}
