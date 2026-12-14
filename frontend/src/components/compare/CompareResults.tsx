import { Minus, PenLine, Plus } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { Comparison, DiffSegment, TextChange } from '../../types/ocr'
import {
  changedEntries,
  fieldChangeLabel,
  firstSegments,
  secondSegments,
  structureKindKey,
  structureValue,
} from '../../utils/compare'
import { Alert } from '../common/Alert'

type CompareTab = 'text' | 'numbers' | 'dates' | 'structure' | 'fields'

/**
 * The comparison: a summary line, "Identical" when nothing differs, then tabs for the text
 * changes, numbers, dates, structure and (when both documents have it) key information. Colour is
 * never the only signal: every change has a text label, and changed words are <ins>/<del>.
 */
export function CompareResults({ comparison }: { comparison: Comparison }) {
  const { t } = useTranslation()
  const tabs: CompareTab[] = ['text', 'numbers', 'dates', 'structure']
  if (comparison.fields) tabs.push('fields')
  const [tab, setTab] = useState<CompareTab>('text')
  const active = tabs.includes(tab) ? tab : 'text'
  const counts: Record<CompareTab, number> = {
    text: changedEntries(comparison.changes),
    numbers: comparison.numbers.length,
    dates: comparison.dates.length,
    structure: comparison.structure.length,
    fields: comparison.fields?.length ?? 0,
  }

  return (
    <div className="space-y-4" data-testid="compare-results">
      {comparison.truncated && (
        <Alert variant="warning" title={t('compare.truncatedTitle')}>
          {t('compare.truncated')}
        </Alert>
      )}
      {comparison.identical ? (
        <Alert variant="info" title={t('compare.identicalTitle')}>
          {t('compare.identical')}
        </Alert>
      ) : null}

      <div
        role="tablist"
        aria-label={t('compare.tabsLabel')}
        className="flex max-w-full gap-1 overflow-x-auto rounded-full border border-stone-200/70 bg-white p-1 shadow-xs"
      >
        {tabs.map((id, index) => (
          <button
            key={id}
            id={`compare-tab-${id}`}
            type="button"
            role="tab"
            aria-selected={active === id}
            aria-controls="compare-panel"
            tabIndex={active === id ? 0 : -1}
            onClick={() => setTab(id)}
            onKeyDown={(event) => {
              const last = tabs.length - 1
              const next =
                event.key === 'ArrowRight'
                  ? (index + 1) % tabs.length
                  : event.key === 'ArrowLeft'
                    ? (index + last) % tabs.length
                    : event.key === 'Home'
                      ? 0
                      : event.key === 'End'
                        ? last
                        : null
              if (next === null) return
              event.preventDefault()
              setTab(tabs[next])
              document.getElementById(`compare-tab-${tabs[next]}`)?.focus()
            }}
            className={`rounded-full px-3 py-1.5 text-sm font-semibold whitespace-nowrap transition sm:px-4 ${
              active === id
                ? 'from-brand-300 to-brand-500 shadow-brand-500/25 text-brand-950 bg-linear-to-r shadow-md'
                : 'hover:bg-brand-50 text-stone-600 hover:text-stone-800'
            }`}
          >
            {t(`compare.tabs.${id}`, { count: counts[id] })}
          </button>
        ))}
      </div>

      <div
        role="tabpanel"
        id="compare-panel"
        aria-labelledby={`compare-tab-${active}`}
        tabIndex={0}
        className="focus-visible:outline-brand-500 rounded-2xl focus-visible:outline-2"
      >
        {active === 'text' && <TextChanges changes={comparison.changes} />}
        {active === 'numbers' && <NumbersTable comparison={comparison} />}
        {active === 'dates' && <DatesTable comparison={comparison} />}
        {active === 'structure' && <StructureList comparison={comparison} />}
        {active === 'fields' && <FieldsTable comparison={comparison} />}
      </div>
    </div>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-2xl bg-stone-50 px-4 py-6 text-center text-sm text-stone-600">
      {children}
    </p>
  )
}

const pageOf = (page: number) => page + 1

/** One label per kind of change, so the list never relies on colour alone. */
function ChangeLabel({ kind }: { kind: 'added' | 'removed' | 'changed' }) {
  const { t } = useTranslation()
  const style = {
    added: 'bg-emerald-100 text-emerald-900',
    removed: 'bg-red-100 text-red-900',
    changed: 'bg-amber-100 text-amber-900',
  }[kind]
  const Icon = { added: Plus, removed: Minus, changed: PenLine }[kind]
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${style}`}
    >
      <Icon className="size-3" aria-hidden />
      {t(`compare.ops.${kind}`)}
    </span>
  )
}

/** Changed words: <del> for text only in the first document, <ins> for text only in the second. */
function Segments({ segments }: { segments: DiffSegment[] }) {
  const { t } = useTranslation()
  return (
    <>
      {segments.map((segment, i) =>
        segment.op === 'delete' ? (
          <del key={i} className="rounded bg-red-100 px-0.5 text-red-900 decoration-2">
            <span className="sr-only">{t('compare.srDeleted')} </span>
            {segment.text}
            <span className="sr-only"> {t('compare.srEnd')}</span>
          </del>
        ) : segment.op === 'insert' ? (
          <ins key={i} className="rounded bg-emerald-100 px-0.5 text-emerald-900 decoration-2">
            <span className="sr-only">{t('compare.srInserted')} </span>
            {segment.text}
            <span className="sr-only"> {t('compare.srEnd')}</span>
          </ins>
        ) : (
          <span key={i}>{segment.text}</span>
        ),
      )}
    </>
  )
}

/** The text changes as one list in reading order; unchanged runs are collapsed to a count. */
function TextChanges({ changes }: { changes: TextChange[] }) {
  const { t } = useTranslation()
  if (changedEntries(changes) === 0) return <Empty>{t('compare.noTextChanges')}</Empty>
  return (
    <ol className="space-y-1.5" aria-label={t('compare.tabs.textLabel')} data-testid="text-changes">
      {changes.map((change, i) => {
        switch (change.op) {
          case 'equal':
            return (
              <li
                key={i}
                className="px-3 py-1 text-xs text-stone-500 italic"
                data-testid="change-equal"
              >
                {t('compare.unchangedLines', { count: change.count })}
              </li>
            )
          case 'added':
            return (
              <li
                key={i}
                className="rounded-xl border-l-4 border-emerald-500 bg-emerald-50/60 px-3 py-2"
                data-testid="change-added"
              >
                <p className="flex flex-wrap items-center gap-2 text-xs text-stone-600">
                  <ChangeLabel kind="added" />
                  {t('compare.inSecond', { page: pageOf(change.second.page) })}
                </p>
                <p className="mt-1 text-sm break-words whitespace-pre-wrap text-stone-900">
                  <ins className="no-underline">{change.second.text}</ins>
                </p>
              </li>
            )
          case 'removed':
            return (
              <li
                key={i}
                className="rounded-xl border-l-4 border-red-500 bg-red-50/60 px-3 py-2"
                data-testid="change-removed"
              >
                <p className="flex flex-wrap items-center gap-2 text-xs text-stone-600">
                  <ChangeLabel kind="removed" />
                  {t('compare.inFirst', { page: pageOf(change.first.page) })}
                </p>
                <p className="mt-1 text-sm break-words whitespace-pre-wrap text-stone-900">
                  <del>{change.first.text}</del>
                </p>
              </li>
            )
          case 'changed':
            return (
              <li
                key={i}
                className="rounded-xl border-l-4 border-amber-500 bg-amber-50/50 px-3 py-2"
                data-testid="change-changed"
              >
                <p className="flex flex-wrap items-center gap-2 text-xs text-stone-600">
                  <ChangeLabel kind="changed" />
                  {t('compare.pages', {
                    first: pageOf(change.first.page),
                    second: pageOf(change.second.page),
                  })}
                </p>
                <dl className="mt-1 space-y-0.5 text-sm break-words whitespace-pre-wrap text-stone-900">
                  <div className="flex gap-2">
                    <dt className="w-16 shrink-0 text-xs font-semibold text-stone-600">
                      {t('compare.before')}
                    </dt>
                    <dd className="min-w-0">
                      <Segments segments={firstSegments(change.segments)} />
                    </dd>
                  </div>
                  <div className="flex gap-2">
                    <dt className="w-16 shrink-0 text-xs font-semibold text-stone-600">
                      {t('compare.after')}
                    </dt>
                    <dd className="min-w-0">
                      <Segments segments={secondSegments(change.segments)} />
                    </dd>
                  </div>
                </dl>
              </li>
            )
          default:
            return null
        }
      })}
    </ol>
  )
}

const TH = 'px-2 py-1.5 text-xs font-semibold text-stone-600'
const TD = 'px-2 py-1.5 align-top break-words'

function NumbersTable({ comparison }: { comparison: Comparison }) {
  const { t } = useTranslation()
  if (comparison.numbers.length === 0) return <Empty>{t('compare.noNumbers')}</Empty>
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[32rem] text-left text-sm" data-testid="number-changes">
        <caption className="sr-only">
          {t('compare.tabs.numbers', { count: comparison.numbers.length })}
        </caption>
        <thead>
          <tr>
            <th scope="col" className={TH}>
              {t('compare.firstDocument')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.secondDocument')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.pagesColumn')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.context')}
            </th>
          </tr>
        </thead>
        <tbody>
          {comparison.numbers.map((n, i) => (
            <tr key={i} className="border-t border-stone-100">
              <td className={TD}>
                <del>{n.first}</del>
              </td>
              <td className={TD}>
                <ins className="font-semibold">{n.second}</ins>
              </td>
              <td className={`${TD} text-xs whitespace-nowrap`}>
                {t('compare.pages', { first: pageOf(n.first_page), second: pageOf(n.second_page) })}
              </td>
              <td className={`${TD} text-xs text-stone-600`}>
                <q>{n.context}</q>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function DatesTable({ comparison }: { comparison: Comparison }) {
  const { t } = useTranslation()
  if (comparison.dates.length === 0) return <Empty>{t('compare.noDates')}</Empty>
  const withReading = (text: string, normalized: string | null) =>
    normalized && normalized !== text
      ? `${text} (${t('keyInfo.normalised', { value: normalized })})`
      : text
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[32rem] text-left text-sm" data-testid="date-changes">
        <caption className="sr-only">
          {t('compare.tabs.dates', { count: comparison.dates.length })}
        </caption>
        <thead>
          <tr>
            <th scope="col" className={TH}>
              {t('compare.firstDocument')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.secondDocument')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.pagesColumn')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.context')}
            </th>
          </tr>
        </thead>
        <tbody>
          {comparison.dates.map((d, i) => (
            <tr key={i} className="border-t border-stone-100">
              <td className={TD}>
                <del>{withReading(d.first, d.first_normalized)}</del>
              </td>
              <td className={TD}>
                <ins className="font-semibold">{withReading(d.second, d.second_normalized)}</ins>
              </td>
              <td className={`${TD} text-xs whitespace-nowrap`}>
                {t('compare.pages', { first: pageOf(d.first_page), second: pageOf(d.second_page) })}
              </td>
              <td className={`${TD} text-xs text-stone-600`}>
                <q>{d.context}</q>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function StructureList({ comparison }: { comparison: Comparison }) {
  const { t } = useTranslation()
  if (comparison.structure.length === 0) return <Empty>{t('compare.noStructure')}</Empty>
  return (
    <ul className="space-y-2" data-testid="structure-changes">
      {comparison.structure.map((s, i) => (
        <li key={i} className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm">
          <p className="font-semibold text-stone-800">
            {t(structureKindKey(s.kind), { kind: s.kind })}
            {s.detail ? (
              <span className="font-normal text-stone-600">
                {' · '}
                {s.kind === 'table_shape'
                  ? t('compare.structure.table', { number: s.detail })
                  : s.detail}
              </span>
            ) : null}
          </p>
          {/* Headings: those only in one document; everything else: each document's value. */}
          <p className="text-stone-700">
            <span className="font-semibold">
              {s.kind === 'headings' ? t('compare.onlyInFirst') : t('compare.firstDocument')}:
            </span>{' '}
            {structureValue(t, s.first)}
          </p>
          <p className="text-stone-700">
            <span className="font-semibold">
              {s.kind === 'headings' ? t('compare.onlyInSecond') : t('compare.secondDocument')}:
            </span>{' '}
            {structureValue(t, s.second)}
          </p>
        </li>
      ))}
    </ul>
  )
}

function FieldsTable({ comparison }: { comparison: Comparison }) {
  const { t, i18n } = useTranslation()
  const fields = comparison.fields ?? []
  if (fields.length === 0) return <Empty>{t('compare.noFields')}</Empty>
  const values = (list: string[]) => (list.length ? list.join('; ') : t('compare.none'))
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[32rem] text-left text-sm" data-testid="field-changes">
        <caption className="sr-only">{t('compare.tabs.fields', { count: fields.length })}</caption>
        <thead>
          <tr>
            <th scope="col" className={TH}>
              {t('compare.field')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.firstDocument')}
            </th>
            <th scope="col" className={TH}>
              {t('compare.secondDocument')}
            </th>
          </tr>
        </thead>
        <tbody>
          {fields.map((field) => (
            <tr key={field.key} className="border-t border-stone-100">
              <th scope="row" className={`${TD} font-semibold text-stone-800`}>
                {fieldChangeLabel(field, i18n.language)}
              </th>
              <td className={TD}>{values(field.first)}</td>
              <td className={TD}>{values(field.second)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
