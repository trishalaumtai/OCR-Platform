import { GitCompareArrows, LoaderCircle, RefreshCw } from 'lucide-react'
import { useEffect, useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router'
import { CompareExplanation } from '../components/compare/CompareExplanation'
import { CompareResults } from '../components/compare/CompareResults'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON } from '../components/common/buttonStyles'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { errorText } from '../i18n/i18n'
import { ApiError, compareDocuments, listDocuments } from '../services/api'
import type { Comparison, StoredDocument } from '../types/ocr'
import { canCompare, comparableDocuments, summaryText } from '../utils/compare'
import { formatDateTime } from '../utils/format'

const asApiError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err))

/**
 * Compare two of the user's finished documents (`/compare?first=…&second=…`). The server compares
 * their reviewed text (corrections applied) on each request and keeps nothing. The result is a
 * summary, the text changes, numbers, dates, structure and key information; an AI explanation can
 * be asked for afterwards, with consent.
 */
export function ComparePage() {
  const { t, i18n } = useTranslation()
  const firstId = useId()
  const secondId = useId()
  const [params, setParams] = useSearchParams()
  const wantedFirst = params.get('first') ?? ''
  const wantedSecond = params.get('second') ?? ''
  const [first, setFirst] = useState(wantedFirst)
  const [second, setSecond] = useState(wantedSecond)
  const [documents, setDocuments] = useState<StoredDocument[] | null>(null)
  const [listError, setListError] = useState<ApiError | null>(null)
  const [listAttempt, setListAttempt] = useState(0)
  const [run, setRun] = useState(0)
  /** The answer for one request (documents and run); anything else is stale. */
  const [answer, setAnswer] = useState<{
    key: string
    comparison: Comparison | null
    error: ApiError | null
  } | null>(null)
  const wanted = canCompare(wantedFirst, wantedSecond)
  const requestKey = `${wantedFirst}:${wantedSecond}:${run}`
  const current = wanted && answer?.key === requestKey ? answer : null
  const comparison = current?.comparison ?? null
  const error = current?.error ?? null
  const comparing = wanted && !current

  // The selects follow the address (e.g. "Compare with…" from My documents, or Back).
  const [shown, setShown] = useState({ first: wantedFirst, second: wantedSecond })
  if (shown.first !== wantedFirst || shown.second !== wantedSecond) {
    setShown({ first: wantedFirst, second: wantedSecond })
    setFirst(wantedFirst)
    setSecond(wantedSecond)
  }

  useEffect(() => {
    const controller = new AbortController()
    listDocuments(controller.signal).then(
      (list) => {
        setDocuments(comparableDocuments(list))
        setListError(null)
      },
      (err: unknown) => {
        if (!controller.signal.aborted) setListError(asApiError(err))
      },
    )
    return () => controller.abort()
  }, [listAttempt])

  // Compare whenever the address names two different documents (and again on "Compare").
  useEffect(() => {
    if (!canCompare(wantedFirst, wantedSecond)) return
    const controller = new AbortController()
    const key = `${wantedFirst}:${wantedSecond}:${run}`
    compareDocuments(wantedFirst, wantedSecond, controller.signal).then(
      (result) => setAnswer({ key, comparison: result, error: null }),
      (err: unknown) => {
        if (!controller.signal.aborted) setAnswer({ key, comparison: null, error: asApiError(err) })
      },
    )
    return () => controller.abort()
  }, [wantedFirst, wantedSecond, run])

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!canCompare(first, second)) return
    if (first === wantedFirst && second === wantedSecond) setRun((n) => n + 1)
    else setParams({ first, second })
  }

  const label = (document: StoredDocument) =>
    t('compare.option', {
      name: document.filename,
      date: formatDateTime(document.created_at, i18n.language),
    })
  const same = Boolean(first && second && first === second)
  const status = comparing
    ? t('compare.comparing')
    : comparison
      ? comparison.identical
        ? t('compare.identicalTitle')
        : t('compare.ready')
      : ''

  return (
    <div className="mx-auto max-w-5xl space-y-5 p-4 sm:p-6">
      <PageHeader title={t('compare.title')} description={t('compare.description')} />

      {listError && (
        <Alert variant="error" title={t('compare.loadFailed')}>
          <p>{errorText(t, i18n.language, listError)}</p>
          <button
            type="button"
            onClick={() => setListAttempt((n) => n + 1)}
            className="mt-2 inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
          >
            <RefreshCw className="size-3.5" aria-hidden /> {t('common.tryAgain')}
          </button>
        </Alert>
      )}

      <Panel>
        <form className="space-y-4 p-5" onSubmit={submit} data-testid="compare-form">
          <div className="grid gap-4 sm:grid-cols-2">
            {(
              [
                [firstId, 'first', first, setFirst],
                [secondId, 'second', second, setSecond],
              ] as const
            ).map(([id, which, value, set]) => (
              <div key={which} className="flex min-w-0 flex-col gap-1">
                <label htmlFor={id} className="text-sm font-semibold text-stone-800">
                  {t(`compare.${which}Label`)}
                </label>
                <select
                  id={id}
                  name={which}
                  value={value}
                  onChange={(event) => set(event.target.value)}
                  disabled={documents === null}
                  className="focus-visible:outline-brand-500 w-full min-w-0 rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 disabled:bg-stone-50"
                >
                  <option value="">{t('compare.choose')}</option>
                  {/* A document named in the address that is not (or no longer) in the list. */}
                  {value && documents && !documents.some((d) => d.job_id === value) && (
                    <option value={value}>{t('compare.unknownDocument')}</option>
                  )}
                  {(documents ?? []).map((document) => (
                    <option key={document.job_id} value={document.job_id}>
                      {label(document)}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
          {documents !== null && documents.length < 2 && (
            <p className="text-sm text-stone-600">
              {t('compare.needTwo')}{' '}
              <Link
                to="/upload"
                className="text-brand-800 font-semibold underline-offset-2 hover:underline"
              >
                {t('review.newDocument')}
              </Link>
            </p>
          )}
          {same && (
            <p className="text-sm font-medium text-red-700" role="alert">
              {t('compare.sameChosen')}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="submit"
              disabled={!canCompare(first, second) || comparing}
              aria-busy={comparing}
              className={`${PRIMARY_BUTTON} py-2`}
            >
              {comparing ? (
                <LoaderCircle className="size-4 animate-spin" aria-hidden />
              ) : (
                <GitCompareArrows className="size-4" aria-hidden />
              )}
              {t('compare.run')}
            </button>
            <p className="text-xs text-stone-500">{t('compare.privacy')}</p>
          </div>
          <p role="status" aria-live="polite" className="sr-only">
            {status}
          </p>
        </form>
      </Panel>

      {error && (
        <Alert variant="error" title={t('compare.failed')}>
          {errorText(t, i18n.language, error)}
        </Alert>
      )}

      {comparison && (
        <Panel title={t('compare.resultTitle')}>
          <div className="space-y-4 p-5">
            <p className="text-sm text-stone-700" data-testid="compare-names">
              {t('compare.names', {
                first: comparison.first.name,
                second: comparison.second.name,
              })}
            </p>
            <p className="text-sm font-semibold text-stone-800" data-testid="compare-summary">
              {summaryText(t, comparison.summary)}
            </p>
            <CompareResults key={`${wantedFirst}:${wantedSecond}`} comparison={comparison} />
          </div>
        </Panel>
      )}

      {comparison && (
        <CompareExplanation
          key={`${wantedFirst}:${wantedSecond}`}
          first={wantedFirst}
          second={wantedSecond}
          pageCount={comparison.first.pages}
          identical={comparison.identical}
        />
      )}
    </div>
  )
}
