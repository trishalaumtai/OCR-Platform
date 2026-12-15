import { LoaderCircle, LogIn, RefreshCw, ScanText } from 'lucide-react'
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
        <LoaderCircle className="size-8 animate-spin text-bronze" aria-hidden />
        <span className="sr-only">{t('common.loading')}</span>
      </div>
    )
  }

  return (
    <div className="relative flex min-h-full flex-col overflow-hidden bg-paper">
      {/* Soft pastel light in the corners — the ground stays paper, never a dark band. */}
      <div
        aria-hidden
        className="pointer-events-none absolute -top-24 -left-24 size-80 rounded-full bg-pastel-peach/50 blur-3xl"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -right-28 top-24 size-80 rounded-full bg-pastel-sky/40 blur-3xl"
      />
      <header className="relative flex justify-end p-4">
        <LanguageSwitch />
      </header>
      <main
        id="main"
        className="relative flex flex-1 items-start justify-center px-4 pt-6 pb-16 sm:pt-16"
      >
        <div className="card relative w-full max-w-sm overflow-hidden p-6 ring-1 ring-pastel-sand/70 sm:p-8">
          {/* Sand ring + dot motif, one of only two places it appears. */}
          <div
            aria-hidden
            className="pointer-events-none absolute -top-20 -right-16 size-52 rounded-full border border-pastel-sand bg-pastel-sand/25"
          />
          <div
            aria-hidden
            className="pointer-events-none absolute -top-6 -right-4 size-20 rounded-full border border-gold/30"
          />
          <div
            aria-hidden
            className="pointer-events-none absolute top-5 right-9 size-2.5 rounded-full bg-gold/50"
          />
          <div className="relative flex items-center gap-2.5">
            <span className="accent-wash flex size-10 items-center justify-center rounded-[14px] shadow-soft-sm ring-1 ring-gold/25">
              <ScanText className="size-5 text-bronze" aria-hidden />
            </span>
            <span className="text-xl font-extrabold tracking-tight text-ink">
              {t('shell.brand.first')} <span className="text-bronze">{t('shell.brand.second')}</span>
            </span>
          </div>
          <p className="eyebrow relative mt-6">Aras Integrasi · AKAL</p>
          <h1 className="relative mt-1.5 text-[28px] leading-tight font-extrabold tracking-[-0.02em] text-ink">
            {t('auth.title')}
          </h1>
          <p className="relative mt-1 text-sm text-body">{t('auth.subtitle')}</p>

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
              <span className="text-sm font-semibold text-body">{t('auth.username')}</span>
              <input
                type="text"
                name="username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="rounded-input mt-1 w-full border border-line bg-paper px-3.5 py-2.5 text-sm text-ink outline-none placeholder:text-muted focus:border-gold focus:bg-surface focus:ring-2 focus:ring-gold/25"
              />
            </label>
            <label className="block">
              <span className="text-sm font-semibold text-body">{t('auth.password')}</span>
              <input
                type="password"
                name="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="rounded-input mt-1 w-full border border-line bg-paper px-3.5 py-2.5 text-sm text-ink outline-none placeholder:text-muted focus:border-gold focus:bg-surface focus:ring-2 focus:ring-gold/25"
              />
            </label>
            <button
              type="submit"
              disabled={busy || !username.trim() || !password}
              className={`${PRIMARY_BUTTON} w-full`}
            >
              {busy ? (
                <LoaderCircle className="size-4 animate-spin" aria-hidden />
              ) : (
                <LogIn className="size-4" aria-hidden />
              )}
              {t('auth.submit')}
            </button>
          </form>
          <p className="mt-5 text-xs text-body">{t('auth.noAccount')}</p>
        </div>
      </main>
    </div>
  )
}
