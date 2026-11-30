import { describeWarning } from '../../utils/plainLanguage'
import { Alert } from '../common/Alert'

export function WarningsList({
  warnings,
  showDetails,
}: {
  warnings: string[]
  showDetails: boolean
}) {
  if (warnings.length === 0) return null
  const items = warnings.map(describeWarning)
  return (
    <Alert
      variant="warning"
      title={warnings.length === 1 ? 'One thing to check' : `${warnings.length} things to check`}
    >
      <ul className="list-disc space-y-0.5 pl-4">
        {items.map((item, i) => (
          <li key={i}>
            {item.page !== null && <strong>Page {item.page}: </strong>}
            {item.message}
            {showDetails && (
              <span className="block font-mono text-[11px] opacity-70">{item.original}</span>
            )}
          </li>
        ))}
      </ul>
    </Alert>
  )
}
