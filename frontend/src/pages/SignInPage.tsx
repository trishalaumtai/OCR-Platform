import {
  Clock3,
  FileOutput,
  LoaderCircle,
  LogIn,
  PencilLine,
  RefreshCw,
  ScanText,
  Table2,
  type LucideIcon,
} from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON } from '../components/common/buttonStyles'
import { LanguageSwitch } from '../components/layout/LanguageSwitch'
import { useAuth } from '../context/authContext'
import { errorText } from '../i18n/i18n'
import { ApiError } from '../services/api'

/**
 * Shown instead of the app until the user signs in. There is no sign-up: accounts are created by
 * an administrator. The password goes only to POST /api/auth/login and is never stored by the page.
 */
export function SignInPage() {
  const { status, reason, signIn, retry } = useAuth()
  const { t, i18n } = useTranslation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | 'unknown' | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || !username.trim() || !password) return
    setBusy(true)
    setError(null)
    try {
      await signIn(username.trim(), password)
    } catch (err) {
      setError(err instanceof ApiError ? err : 'unknown')
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  if (status === 'loading') {
    return (
      <div className="flex h-full items-center justify-center" role="status">
        <LoaderCircle className="text-amber size-8 animate-spin" aria-hidden />
        <span className="sr-only">{t('common.loading')}</span>
      </div>
    )
  }

  return (
    // Wide screens: an amber brand panel beside the form. Phones: the form alone, brand above it.
    <div className="bg-paper grid min-h-full lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <BrandPanel />
      <div className="flex min-h-full flex-col">
        <header className="flex items-center justify-between p-4 sm:p-6">
          <Brand className="lg:invisible" />
          <LanguageSwitch />
        </header>
        <main
          id="main"
          className="flex flex-1 items-start justify-center px-4 pt-4 pb-16 sm:pt-10 lg:items-center lg:pt-0"
        >
          <div className="card ring-line relative w-full max-w-sm overflow-hidden p-6 ring-1 sm:p-8">
            {/* One thin amber rule along the top of the white card. */}
            <div aria-hidden className="bg-amber absolute inset-x-0 top-0 h-[3px]" />
            <h1 className="text-ink pt-1 text-[28px] leading-tight font-extrabold tracking-[-0.02em]">
              {t('auth.title')}
            </h1>
            <p className="text-body mt-1 text-sm">{t('auth.subtitle')}</p>

            <div className="mt-5 space-y-3">
              {reason === 'expired' && <Alert variant="info">{t('auth.expired')}</Alert>}
              {reason === 'disabled' && <Alert variant="error">{t('auth.disabled')}</Alert>}
              {reason === 'unreachable' && !error && (
                <Alert variant="error" title={t('auth.unreachableTitle')}>
                  <p>{t('auth.unreachableBody')}</p>
                  <button
                    type="button"
                    onClick={retry}
                    className="mt-2 inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
                  >
                    <RefreshCw className="size-3.5" aria-hidden /> {t('common.tryAgain')}
                  </button>
                </Alert>
              )}
              {error && (
                <Alert variant="error">
                  {error === 'unknown' ? t('auth.failed') : errorText(t, i18n.language, error)}
                </Alert>
              )}
            </div>

            <form className="mt-5 space-y-4" onSubmit={submit} noValidate>
              <label className="block">
                <span className="text-body text-sm font-semibold">{t('auth.username')}</span>
                <input
                  type="text"
                  name="username"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className={INPUT}
                />
              </label>
              <label className="block">
                <span className="text-body text-sm font-semibold">{t('auth.password')}</span>
                <input
                  type="password"
                  name="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={INPUT}
                />
              </label>
              <button
                type="submit"
                disabled={busy || !username.trim() || !password}
                className={`${PRIMARY_BUTTON} w-full py-3`}
              >
                {busy ? (
                  <LoaderCircle className="size-4 animate-spin" aria-hidden />
                ) : (
                  <LogIn className="size-4" aria-hidden />
                )}
                {t('auth.submit')}
              </button>
            </form>
            <p className="border-line text-body mt-6 border-t pt-4 text-xs leading-relaxed">
              {t('auth.noAccount')}
            </p>
          </div>
        </main>
      </div>
    </div>
  )
}

const INPUT =
  'rounded-input mt-1 w-full border border-line bg-paper px-3.5 py-3 text-sm text-ink outline-none placeholder:text-muted focus:border-amber focus:bg-surface focus:ring-2 focus:ring-amber/25'

function Brand({ className = '' }: { className?: string }) {
  const { t } = useTranslation()
  return (
    <span className={`flex items-center gap-2.5 ${className}`}>
      <span className="bg-amber shadow-soft-sm ring-gold/60 flex size-10 items-center justify-center rounded-[14px] ring-1">
        <ScanText className="text-on-amber size-5" aria-hidden />
      </span>
      <span className="text-ink text-xl font-extrabold tracking-tight">
        {t('shell.brand.first')} <span className="text-bronze">{t('shell.brand.second')}</span>
      </span>
    </span>
  )
}

/** What the platform does, each point with its own pastel icon tile (on the amber brand panel). */
const POINTS: { key: string; icon: LucideIcon; tile: string }[] = [
  { key: 'read', icon: Table2, tile: 'bg-pastel-sky text-sky-ink ring-sky-mid/60' },
  { key: 'review', icon: PencilLine, tile: 'bg-pastel-sage text-sage-ink ring-sage-mid/60' },
  { key: 'export', icon: FileOutput, tile: 'bg-pastel-lilac text-lilac-ink ring-lilac-mid/60' },
  { key: 'privacy', icon: Clock3, tile: 'bg-pastel-rose text-rose-ink ring-rose-mid/60' },
]

function BrandPanel() {
  const { t } = useTranslation()
  return (
    <aside className="bg-amber-light relative hidden overflow-hidden lg:flex lg:flex-col lg:justify-between lg:p-12 xl:p-16">
      {/* Two flat, soft circles for depth: decoration only. */}
      <span aria-hidden className="bg-amber/25 absolute -top-24 -right-24 size-80 rounded-full" />
      <span
        aria-hidden
        className="bg-surface/35 absolute -bottom-32 -left-20 size-96 rounded-full"
      />
      <Brand className="relative" />
      <div className="relative max-w-lg">
        <p className="text-brown-deep text-[40px] leading-[1.08] font-extrabold tracking-[-0.025em] xl:text-[46px]">
          {t('auth.panel.title')}
        </p>
        <ul className="mt-8 space-y-3">
          {POINTS.map(({ key, icon: Icon, tile }) => (
            <li
              key={key}
              className="rounded-panel bg-surface/80 text-ink shadow-soft-sm flex items-center gap-3 p-3 pr-4 text-sm font-semibold ring-1 ring-white/60"
            >
              <span
                className={`flex size-9 shrink-0 items-center justify-center rounded-[12px] ring-1 ${tile}`}
              >
                <Icon className="size-4.5" aria-hidden />
              </span>
              {t(`auth.panel.${key}`)}
            </li>
          ))}
        </ul>
      </div>
      <p className="text-brown-deep/80 relative text-xs font-semibold">
        {t('shell.version', { version: '0.1.0' })}
      </p>
    </aside>
  )
}
