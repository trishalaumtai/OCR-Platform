const TONES = {
  success: 'bg-sage-ink',
  danger: 'bg-rose-ink',
  warning: 'bg-butter-ink',
  neutral: 'bg-muted',
} as const

export function StatusDot({ tone }: { tone: keyof typeof TONES }) {
  return <span className={`inline-block size-2 rounded-full ${TONES[tone]}`} aria-hidden />
}
