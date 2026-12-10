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
        <LoaderCircle className="text-brand-500 size-8 animate-spin" aria-hidden />
        <span className="sr-only">{t('common.loading')}</span>
      </div>
    )
  }

  return (
    <div className="flex min-h-full flex-col">
      <header className="flex justify-end p-4">
        <LanguageSwitch />
      </header>
      <main id="main" className="flex flex-1 items-start justify-center px-4 pt-6 pb-16 sm:pt-16">
        <div className="card w-full max-w-sm p-6 sm:p-8">
          <div className="flex items-center gap-2.5">
            <span className="from-brand-400 to-brand-600 shadow-brand-500/30 flex size-10 items-center justify-center rounded-xl bg-linear-to-br shadow-sm">
              <ScanText className="text-brand-950 size-5" aria-hidden />
            </span>
            <span className="text-xl font-extrabold tracking-tight">
              {t('shell.brand.first')}{' '}
              <span className="text-brand-700">{t('shell.brand.second')}</span>
            </span>
          </div>
          <h1 className="mt-6 text-2xl font-extrabold tracking-tight text-stone-800">
            {t('auth.title')}
          </h1>
          <p className="mt-1 text-sm text-stone-600">{t('auth.subtitle')}</p>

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
              <span className="text-sm font-semibold text-stone-700">{t('auth.username')}</span>
              <input
                type="text"
                name="username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="focus:border-brand-400 focus:ring-brand-200 mt-1 w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm outline-none focus:ring-2"
              />
            </label>
            <label className="block">
              <span className="text-sm font-semibold text-stone-700">{t('auth.password')}</span>
              <input
                type="password"
                name="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="focus:border-brand-400 focus:ring-brand-200 mt-1 w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm outline-none focus:ring-2"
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
          <p className="mt-5 text-xs text-stone-600">{t('auth.noAccount')}</p>
        </div>
      </main>
    </div>
  )
}
