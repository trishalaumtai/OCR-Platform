const TONES = {
  success: 'bg-emerald-500',
  danger: 'bg-red-500',
  warning: 'bg-orange-500',
  neutral: 'bg-stone-400',
} as const

export function StatusDot({ tone }: { tone: keyof typeof TONES }) {
  return <span className={`inline-block size-2 rounded-full ${TONES[tone]}`} aria-hidden />
}
