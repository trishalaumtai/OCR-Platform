import {
  Ban,
  Check,
  LoaderCircle,
  PencilLine,
  Plus,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { AiTasksApi, AssistantStatusApi } from '../../hooks/useAiTasks'
import { ApiError, extractFields, saveFieldCorrections } from '../../services/api'
import type { AiTaskOf, FieldSuggestion } from '../../types/aiTools'
import {
  LINE_ITEM_COLUMNS,
  type FieldCorrections,
  type FieldRequest,
  type FieldSource,
  type FieldValue,
  type FormCheckbox,
  type FormField,
  type LineItemRow,
  type ReviewedField,
  type ReviewedFields,
} from '../../types/ocr'
import { formatDateTime } from '../../utils/format'
import {
  acceptFieldSuggestion,
  checkboxGroups,
  cleanLineItemRows,
  correctionsOf,
  editedValues,
  emptyLineItemRow,
  fieldLabel,
  fieldsForAi,
  sameValueTexts,
  sourceKey,
  withFieldValues,
  withCheckbox,
  withLineItems,
  withoutCorrection,
} from '../../utils/fields'
import { taskActive, taskErrorKey } from '../../utils/aiTools'
import { useConsentRun } from '../../hooks/useConsentRun'
import { ConsentDialog } from '../ai/ConsentDialog'
import { AiBadge, ErrorAlert, PageLink, TaskProgress, type LocateFn } from '../ai/AiTaskParts'
import { Alert } from '../common/Alert'
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../common/buttonStyles'
import { FieldRequestEditor } from '../upload/FieldRequestEditor'

const MAX_VALUE_CHARS = 500

interface KeyInformationViewProps {
  jobId: string
  fields: ReviewedFields
  /** Stores the server's latest reviewed fields in the session. */
  onFields: (fields: ReviewedFields) => void
  onLocate: LocateFn
  pageCount: number
  assistant: AssistantStatusApi
  aiTasks: AiTasksApi
}

const SMALL_BUTTON = `${SECONDARY_BUTTON} px-2.5 py-1 text-xs`

/**
 * Key information found by rules (no AI): each field with its values, where each came from, the
 * place on the page and the source text. The user corrects values, marks a field as not in the
 * document, or resets it; line items are edited as a table. "Ask AI to fill missing fields" runs
 * after consent and only suggests: each value is added only when the user accepts it.
 */
export function KeyInformationView({
  jobId,
  fields,
  onFields,
  onLocate,
  pageCount,
  assistant,
  aiTasks,
}: KeyInformationViewProps) {
  const { t, i18n } = useTranslation()
  const [saving, setSaving] = useState<string | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [editing, setEditing] = useState<string | null>(null)

  /** Saves the whole corrections map (PUT replaces it) and shows the server's answer. */
  async function save(key: string, corrections: FieldCorrections): Promise<boolean> {
    setSaving(key)
    setError(null)
    try {
      onFields(await saveFieldCorrections(jobId, corrections))
      return true
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
      return false
    } finally {
      setSaving(null)
    }
  }

  const current = () => correctionsOf(fields)
  const found = fields.items.filter((item) => item.status === 'found').length

  return (
    <div className="space-y-4" data-testid="key-information">
      <ExtractAgain jobId={jobId} fields={fields} onFields={onFields} disabled={saving !== null} />

      <p className="text-xs text-stone-600" aria-live="polite">
        {t('keyInfo.summary', {
          found,
          count: fields.items.length,
          category: t(`keyInfo.categories.${fields.category}`, { defaultValue: fields.category }),
        })}{' '}
        {fields.extracted_at &&
          t('keyInfo.extractedAt', { date: formatDateTime(fields.extracted_at, i18n.language) })}
      </p>

      <ErrorAlert title={t('keyInfo.saveFailed')} error={error} />

      {fields.items.length === 0 ? (
        <Alert variant="info">{t('keyInfo.noFields')}</Alert>
      ) : (
        <ul className="space-y-2" aria-label={t('keyInfo.listLabel')}>
          {fields.items.map((field) => (
            <FieldCard
              key={field.key}
              field={field}
              editing={editing === field.key}
              busy={saving !== null}
              saving={saving === field.key}
              onEdit={() => setEditing(field.key)}
              onCancel={() => setEditing(null)}
              onSave={async (texts) => {
                if (sameValueTexts(field.values, texts)) {
                  setEditing(null)
                  return
                }
                const ok = await save(
                  field.key,
                  withFieldValues(current(), field.key, editedValues(field.values, texts)),
                )
                if (ok) setEditing(null)
              }}
              onNotInDocument={() =>
                void save(field.key, withFieldValues(current(), field.key, []))
              }
              onReset={() => void save(field.key, withoutCorrection(current(), field.key))}
              onLocate={onLocate}
            />
          ))}
        </ul>
      )}

      {fields.line_items && (
        <LineItemsEditor
          key={JSON.stringify(fields.line_items.rows)}
          rows={fields.line_items.rows}
          corrected={fields.line_items.corrected}
          busy={saving !== null}
          saving={saving === 'line_items'}
          onSave={(rows) => save('line_items', withLineItems(current(), cleanLineItemRows(rows)))}
          onReset={() => void save('line_items', withoutCorrection(current(), 'line_items'))}
          onLocate={onLocate}
        />
      )}

      {fields.form_fields && fields.form_fields.length > 0 && (
        <FormFieldsTable formFields={fields.form_fields} onLocate={onLocate} />
      )}

      {fields.checkboxes && fields.checkboxes.length > 0 && (
        <CheckboxList
          boxes={fields.checkboxes}
          busy={saving !== null}
          saving={saving}
          onToggle={(box, checked) =>
            void save(`checkbox:${box.id}`, withCheckbox(fields, box, checked))
          }
          onLocate={onLocate}
        />
      )}

      <AiFill
        fields={fields}
        pageCount={pageCount}
        assistant={assistant}
        aiTasks={aiTasks}
        busy={saving !== null}
        onAccept={async (suggestion) => {
          const corrections = acceptFieldSuggestion(fields, suggestion)
          if (!corrections) return false
          return save(`ai:${suggestion.id}`, corrections)
        }}
        onLocate={onLocate}
      />
    </div>
  )
}

/** Category and custom fields, and "Extract again" (keeps corrections of fields that remain). */
function ExtractAgain({
  jobId,
  fields,
  onFields,
  disabled,
}: {
  jobId: string
  fields: ReviewedFields
  onFields: (fields: ReviewedFields) => void
  disabled: boolean
}) {
  const { t } = useTranslation()
  const [request, setRequest] = useState<FieldRequest>({
    category: fields.category,
    custom_fields: fields.custom_fields ?? [],
  })
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)

  async function run() {
    setRunning(true)
    setError(null)
    try {
      onFields(await extractFields(jobId, request))
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setRunning(false)
    }
  }

  return (
    <details className="group rounded-2xl border border-stone-200 bg-white">
      <summary className="focus-visible:outline-brand-500 cursor-pointer rounded-2xl px-4 py-2.5 text-sm font-semibold text-stone-700 focus-visible:outline-2">
        {t('keyInfo.changeRequest')}
      </summary>
      <div className="space-y-3 border-t border-stone-100 p-4">
        <FieldRequestEditor value={request} onChange={setRequest} disabled={running || disabled} />
        <p className="text-xs text-stone-500">{t('keyInfo.extractAgainHint')}</p>
        <button
          type="button"
          onClick={() => void run()}
          disabled={running || disabled}
          aria-busy={running}
          className={SECONDARY_BUTTON}
        >
          {running ? (
            <LoaderCircle className="size-4 animate-spin" aria-hidden />
          ) : (
            <RefreshCw className="size-4" aria-hidden />
          )}
          {t('keyInfo.extractAgain')}
        </button>
        <ErrorAlert title={t('keyInfo.extractFailed')} error={error} />
      </div>
    </details>
  )
}

const SOURCE_STYLE: Record<FieldSource, string> = {
  document: 'bg-stone-100 text-stone-700',
  user: 'bg-sky-50 text-sky-900',
  ai: 'bg-violet-50 text-violet-800',
  ai_inferred: 'bg-orange-50 text-orange-900',
}

function SourceBadge({ source }: { source: FieldSource }) {
  const { t } = useTranslation()
  return (
    <span
      className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold ${SOURCE_STYLE[source] ?? SOURCE_STYLE.document}`}
    >
      {t(sourceKey(source))}
    </span>
  )
}

function ValueLine({ value, onLocate }: { value: FieldValue; onLocate: LocateFn }) {
  const { t } = useTranslation()
  return (
    <li className="min-w-0 space-y-1">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-sm font-semibold break-words text-stone-900">{value.value}</span>
        {value.normalized && value.normalized !== value.value && (
          <span className="text-xs text-stone-500">
            ({t('keyInfo.normalised', { value: value.normalized })})
          </span>
        )}
        <SourceBadge source={value.source} />
        {value.page !== null && value.page !== undefined && (
          <PageLink page={value.page} element={value.element} onLocate={onLocate} />
        )}
      </p>
      {value.evidence && (
        <p className="text-xs break-words text-stone-600">
          <span className="font-semibold">{t('keyInfo.evidence')}</span>{' '}
          <q className="whitespace-pre-wrap">{value.evidence}</q>
        </p>
      )}
    </li>
  )
}

function FieldCard({
  field,
  editing,
  busy,
  saving,
  onEdit,
  onCancel,
  onSave,
  onNotInDocument,
  onReset,
  onLocate,
}: {
  field: ReviewedField
  editing: boolean
  busy: boolean
  saving: boolean
  onEdit: () => void
  onCancel: () => void
  onSave: (texts: string[]) => void
  onNotInDocument: () => void
  onReset: () => void
  onLocate: LocateFn
}) {
  const { t } = useTranslation()
  const label = fieldLabel(t, field)
  const headingId = useId()
  return (
    <li
      className="card min-w-0 space-y-2 p-4"
      aria-labelledby={headingId}
      data-testid="key-field"
      data-field={field.key}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <h3 id={headingId} className="min-w-0 flex-1 text-sm font-bold break-words text-stone-800">
          {label}
          {field.key.startsWith('custom:') && (
            <span className="ml-2 text-[11px] font-semibold text-stone-500">
              {t('keyInfo.customBadge')}
            </span>
          )}
        </h3>
        {field.corrected && (
          <span className="bg-brand-100 text-brand-800 rounded-full px-2 py-0.5 text-[11px] font-semibold">
            {t('keyInfo.corrected')}
          </span>
        )}
        {saving && <LoaderCircle className="size-3.5 animate-spin text-stone-500" aria-hidden />}
      </div>

      {editing ? (
        <ValueEditor
          field={field}
          label={label}
          saving={saving}
          onSave={onSave}
          onCancel={onCancel}
        />
      ) : (
        <>
          {field.values.length === 0 ? (
            <p className="text-sm text-stone-500">
              {field.corrected ? t('keyInfo.markedMissing') : t('keyInfo.sources.missing')}
            </p>
          ) : (
            <ul className="space-y-2">
              {field.values.map((value, i) => (
                <ValueLine key={i} value={value} onLocate={onLocate} />
              ))}
            </ul>
          )}
          <div className="flex flex-wrap gap-1.5 pt-1">
            <button
              type="button"
              onClick={onEdit}
              disabled={busy}
              aria-label={t('keyInfo.editNamed', { name: label })}
              className={SMALL_BUTTON}
            >
              <PencilLine className="size-3.5" aria-hidden /> {t('keyInfo.edit')}
            </button>
            {field.values.length > 0 && (
              <button
                type="button"
                onClick={onNotInDocument}
                disabled={busy}
                aria-label={t('keyInfo.notInDocumentNamed', { name: label })}
                className={SMALL_BUTTON}
              >
                <Ban className="size-3.5" aria-hidden /> {t('keyInfo.notInDocument')}
              </button>
            )}
            {field.corrected && (
              <button
                type="button"
                onClick={onReset}
                disabled={busy}
                aria-label={t('keyInfo.resetNamed', { name: label })}
                className={SMALL_BUTTON}
              >
                <RotateCcw className="size-3.5" aria-hidden /> {t('keyInfo.reset')}
              </button>
            )}
          </div>
          {field.corrected && field.original_values.length > 0 && (
            <p className="text-xs text-stone-500">
              {t('keyInfo.originalWas', {
                values: field.original_values.map((v) => v.value).join('; '),
              })}
            </p>
          )}
        </>
      )}
    </li>
  )
}

/** Inline edit: one box per value (several for fields that can have more than one). */
function ValueEditor({
  field,
  label,
  saving,
  onSave,
  onCancel,
}: {
  field: ReviewedField
  label: string
  saving: boolean
  onSave: (texts: string[]) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const id = useId()
  const [texts, setTexts] = useState<string[]>(
    field.values.length ? field.values.map((v) => v.value) : [''],
  )
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault()
        onSave(texts)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault()
          onCancel()
        }
      }}
    >
      {texts.map((text, i) => (
        <div key={i} className="flex min-w-0 items-center gap-2">
          <label htmlFor={`${id}-${i}`} className="sr-only">
            {field.multiple ? t('keyInfo.valueNumbered', { name: label, number: i + 1 }) : label}
          </label>
          <input
            id={`${id}-${i}`}
            type="text"
            value={text}
            maxLength={MAX_VALUE_CHARS}
            autoFocus={i === 0}
            onChange={(e) => setTexts((list) => list.map((v, j) => (j === i ? e.target.value : v)))}
            className="focus:border-brand-400 focus:ring-brand-200 block min-w-0 flex-1 rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-sm outline-none focus:ring-2"
          />
          {field.multiple && texts.length > 1 && (
            <button
              type="button"
              onClick={() => setTexts((list) => list.filter((_, j) => j !== i))}
              aria-label={t('keyInfo.removeValue', { number: i + 1 })}
              title={t('keyInfo.removeValue', { number: i + 1 })}
              className="rounded-full p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-800"
            >
              <X className="size-4" />
            </button>
          )}
        </div>
      ))}
      <p className="text-xs text-stone-500">{t('keyInfo.editHint')}</p>
      <div className="flex flex-wrap gap-1.5">
        {field.multiple && texts.length < 50 && (
          <button
            type="button"
            onClick={() => setTexts((list) => [...list, ''])}
            className={SMALL_BUTTON}
          >
            <Plus className="size-3.5" aria-hidden /> {t('keyInfo.addValue')}
          </button>
        )}
        <button type="submit" disabled={saving} className={SMALL_BUTTON}>
          <Check className="size-3.5" aria-hidden /> {t('keyInfo.save')}
        </button>
        <button type="button" onClick={onCancel} className={SMALL_BUTTON}>
          {t('common.cancel')}
        </button>
      </div>
    </form>
  )
}

function LineItemsEditor({
  rows: savedRows,
  corrected,
  busy,
  saving,
  onSave,
  onReset,
  onLocate,
}: {
  rows: LineItemRow[]
  corrected: boolean
  busy: boolean
  saving: boolean
  onSave: (rows: LineItemRow[]) => Promise<boolean>
  onReset: () => void
  onLocate: LocateFn
}) {
  const { t } = useTranslation()
  const [rows, setRows] = useState<LineItemRow[]>(savedRows)
  const dirty = JSON.stringify(rows) !== JSON.stringify(savedRows)
  const columnLabel = (column: string) => t(`keyInfo.lineItems.columns.${column}`)

  return (
    <section className="card min-w-0 space-y-3 p-4" aria-labelledby="line-items-heading">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="line-items-heading" className="min-w-0 flex-1 text-sm font-bold text-stone-800">
          {t('keyInfo.lineItems.title')}
        </h3>
        {corrected && (
          <span className="bg-brand-100 text-brand-800 rounded-full px-2 py-0.5 text-[11px] font-semibold">
            {t('keyInfo.corrected')}
          </span>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[36rem] text-left text-sm">
          <caption className="sr-only">{t('keyInfo.lineItems.title')}</caption>
          <thead className="text-xs text-stone-600">
            <tr>
              {LINE_ITEM_COLUMNS.map((column) => (
                <th key={column} scope="col" className="px-1.5 py-1.5">
                  {columnLabel(column)}
                </th>
              ))}
              <th scope="col" className="px-1.5 py-1.5">
                {t('keyInfo.lineItems.source')}
              </th>
              <th scope="col" className="px-1.5 py-1.5">
                <span className="sr-only">{t('keyInfo.lineItems.actions')}</span>
              </th>
            </tr>
          </thead>
          <tbody className="align-top">
            {rows.map((row, i) => (
              <tr key={i} className="border-t border-stone-100">
                {LINE_ITEM_COLUMNS.map((column) => (
                  <td key={column} className="px-1.5 py-1">
                    <input
                      type="text"
                      value={row[column] ?? ''}
                      maxLength={MAX_VALUE_CHARS}
                      disabled={busy}
                      aria-label={t('keyInfo.lineItems.cell', {
                        column: columnLabel(column),
                        row: i + 1,
                      })}
                      onChange={(e) =>
                        setRows((list) =>
                          list.map((r, j) => (j === i ? { ...r, [column]: e.target.value } : r)),
                        )
                      }
                      className="focus:border-brand-400 focus:ring-brand-200 block w-full min-w-20 rounded-lg border border-stone-200 bg-white px-2 py-1 text-sm outline-none focus:ring-2"
                    />
                  </td>
                ))}
                <td className="px-1.5 py-1 text-xs whitespace-nowrap">
                  {row.page !== null && row.page !== undefined ? (
                    <PageLink page={row.page} onLocate={onLocate} />
                  ) : (
                    <span className="text-stone-500">{t('keyInfo.sources.user')}</span>
                  )}
                </td>
                <td className="px-1.5 py-1">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setRows((list) => list.filter((_, j) => j !== i))}
                    aria-label={t('keyInfo.lineItems.removeRow', { row: i + 1 })}
                    title={t('keyInfo.lineItems.removeRow', { row: i + 1 })}
                    className="rounded-full p-1.5 text-stone-500 hover:bg-stone-100 hover:text-red-700 disabled:opacity-50"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && (
        <p className="text-sm text-stone-500">{t('keyInfo.lineItems.empty')}</p>
      )}
      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          disabled={busy}
          onClick={() => setRows((list) => [...list, emptyLineItemRow()])}
          className={SMALL_BUTTON}
        >
          <Plus className="size-3.5" aria-hidden /> {t('keyInfo.lineItems.addRow')}
        </button>
        <button
          type="button"
          disabled={busy || !dirty}
          aria-busy={saving}
          onClick={() => void onSave(rows)}
          className={SMALL_BUTTON}
        >
          <Check className="size-3.5" aria-hidden /> {t('keyInfo.lineItems.save')}
        </button>
        {dirty && (
          <button type="button" onClick={() => setRows(savedRows)} className={SMALL_BUTTON}>
            {t('keyInfo.lineItems.discard')}
          </button>
        )}
        {corrected && (
          <button type="button" disabled={busy} onClick={onReset} className={SMALL_BUTTON}>
            <RotateCcw className="size-3.5" aria-hidden /> {t('keyInfo.reset')}
          </button>
        )}
      </div>
    </section>
  )
}

/**
 * Every labelled line of the form ("Label: value"), read-only: a wrong one is fixed by correcting
 * the text on the Text tab and extracting again.
 */
function FormFieldsTable({
  formFields,
  onLocate,
}: {
  formFields: FormField[]
  onLocate: LocateFn
}) {
  const { t } = useTranslation()
  return (
    <section
      className="card min-w-0 space-y-3 p-4"
      aria-labelledby="form-fields-heading"
      data-testid="form-fields"
    >
      <h3 id="form-fields-heading" className="text-sm font-bold text-stone-800">
        {t('keyInfo.formFields.title')}
      </h3>
      <p className="text-xs text-stone-600">{t('keyInfo.formFields.hint')}</p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[32rem] text-left text-sm">
          <caption className="sr-only">{t('keyInfo.formFields.title')}</caption>
          <thead className="text-xs text-stone-600">
            <tr>
              <th scope="col" className="px-1.5 py-1.5">
                {t('keyInfo.formFields.label')}
              </th>
              <th scope="col" className="px-1.5 py-1.5">
                {t('keyInfo.formFields.value')}
              </th>
              <th scope="col" className="px-1.5 py-1.5">
                {t('keyInfo.formFields.page')}
              </th>
              <th scope="col" className="px-1.5 py-1.5">
                {t('keyInfo.formFields.evidence')}
              </th>
            </tr>
          </thead>
          <tbody className="align-top">
            {formFields.map((field) => (
              <tr key={field.id} className="border-t border-stone-100" data-testid="form-field">
                <th scope="row" className="px-1.5 py-1.5 font-semibold break-words text-stone-800">
                  {field.label}
                </th>
                <td className="px-1.5 py-1.5 break-words text-stone-900">{field.value}</td>
                <td className="px-1.5 py-1.5 whitespace-nowrap">
                  <PageLink page={field.page} element={field.element} onLocate={onLocate} />
                </td>
                <td className="px-1.5 py-1.5 text-xs break-words text-stone-600">
                  <q className="whitespace-pre-wrap">{field.evidence}</q>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/**
 * The tick boxes found in the text, grouped by their question. Each is a real checkbox showing
 * what was read; changing it saves a correction (the other corrections are kept). The state is
 * also written out ("Ticked" / "Not ticked"), and the note says that a tick the OCR could not read
 * may be missing.
 */
function CheckboxList({
  boxes,
  busy,
  saving,
  onToggle,
  onLocate,
}: {
  boxes: FormCheckbox[]
  busy: boolean
  saving: string | null
  onToggle: (box: FormCheckbox, checked: boolean) => void
  onLocate: LocateFn
}) {
  const { t } = useTranslation()
  const id = useId()
  return (
    <section
      className="card min-w-0 space-y-3 p-4"
      aria-labelledby="checkboxes-heading"
      data-testid="checkboxes"
    >
      <h3 id="checkboxes-heading" className="text-sm font-bold text-stone-800">
        {t('keyInfo.checkboxes.title')}
      </h3>
      <p className="text-xs text-stone-600">{t('keyInfo.checkboxes.note')}</p>
      <p className="text-xs text-stone-500">{t('keyInfo.checkboxes.hint')}</p>
      {checkboxGroups(boxes).map(({ group, boxes: groupBoxes }, groupIndex) => (
        <fieldset key={group ?? `none-${groupIndex}`} className="min-w-0 space-y-1.5">
          <legend className="mb-1 text-xs font-bold text-stone-700">
            {group ?? t('keyInfo.checkboxes.noGroup')}
          </legend>
          <ul className="space-y-1.5">
            {groupBoxes.map((box) => {
              const inputId = `${id}-${box.id}`
              const stateId = `${inputId}-state`
              const busyHere = saving === `checkbox:${box.id}`
              return (
                <li
                  key={box.id}
                  className="flex flex-wrap items-center gap-x-2 gap-y-1"
                  data-testid="checkbox-item"
                  data-checkbox={box.id}
                >
                  <input
                    id={inputId}
                    type="checkbox"
                    checked={box.checked}
                    disabled={busy}
                    aria-describedby={stateId}
                    onChange={(event) => onToggle(box, event.target.checked)}
                    className="accent-brand-600 size-4 shrink-0 cursor-pointer disabled:cursor-wait"
                  />
                  <label
                    htmlFor={inputId}
                    className="min-w-0 cursor-pointer text-sm break-words text-stone-900"
                  >
                    {box.label}
                  </label>
                  <span id={stateId} className="text-xs text-stone-600">
                    (
                    {box.checked
                      ? t('keyInfo.checkboxes.ticked')
                      : t('keyInfo.checkboxes.notTicked')}
                    {box.corrected &&
                      box.original_checked !== undefined &&
                      ` · ${t('keyInfo.checkboxes.originally', {
                        state: box.original_checked
                          ? t('keyInfo.checkboxes.ticked')
                          : t('keyInfo.checkboxes.notTicked'),
                      })}`}
                    )
                  </span>
                  {box.corrected && (
                    <span className="bg-brand-100 text-brand-800 rounded-full px-2 py-0.5 text-[11px] font-semibold">
                      {t('keyInfo.corrected')}
                    </span>
                  )}
                  <PageLink page={box.page} element={box.element} onLocate={onLocate} />
                  {busyHere && (
                    <LoaderCircle className="size-3.5 animate-spin text-stone-500" aria-hidden />
                  )}
                </li>
              )
            })}
          </ul>
        </fieldset>
      ))}
    </section>
  )
}

/** "Ask AI to fill missing fields": consent, a fields task, then Accept/Reject per suggestion. */
function AiFill({
  fields,
  pageCount,
  assistant,
  aiTasks,
  busy,
  onAccept,
  onLocate,
}: {
  fields: ReviewedFields
  pageCount: number
  assistant: AssistantStatusApi
  aiTasks: AiTasksApi
  busy: boolean
  onAccept: (suggestion: FieldSuggestion) => Promise<boolean>
  onLocate: LocateFn
}) {
  const { t } = useTranslation()
  const consent = useConsentRun(aiTasks.start)
  const [deciding, setDeciding] = useState<string | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const candidates = fieldsForAi(fields)
  const latest = (aiTasks.tasks ?? []).find((task) => task.tool === 'fields') as
    AiTaskOf<'fields'> | undefined
  const running = latest ? taskActive(latest) : false
  const { status, ready } = assistant

  async function decide(suggestion: FieldSuggestion, accept: boolean) {
    if (!latest) return
    setDeciding(suggestion.id)
    setError(null)
    try {
      // Accept: the value is stored as a field correction first, then the decision is recorded.
      if (accept && !(await onAccept(suggestion))) return
      await aiTasks.decide(latest.id, suggestion.id, accept ? 'accepted' : 'rejected')
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setDeciding(null)
    }
  }

  const labelOf = (key: string) => {
    const field = fields.items.find((item) => item.key === key)
    return field ? fieldLabel(t, field) : key
  }

  return (
    <section
      className="space-y-3 rounded-2xl border border-violet-100 bg-violet-50/30 p-4"
      aria-labelledby="ai-fill-heading"
    >
      <h3 id="ai-fill-heading" className="flex items-center gap-2 text-sm font-bold text-stone-800">
        <Sparkles className="size-4 text-violet-700" aria-hidden /> {t('keyInfo.ai.title')}
      </h3>
      <p className="text-xs text-stone-600">{t('keyInfo.ai.description')}</p>
      {status !== 'checking' && !ready && (
        <p className="text-xs font-medium text-stone-700" role="status">
          {typeof status === 'object' && !status.enabled
            ? t('aiTools.unavailable.disabled')
            : t('aiTools.unavailable.unavailable')}
        </p>
      )}
      <button
        type="button"
        onClick={() => consent.ask({ tool: 'fields', params: {} })}
        disabled={!ready || running || candidates.length === 0}
        className={`${PRIMARY_BUTTON} py-2`}
      >
        <Sparkles className="size-4" aria-hidden /> {t('keyInfo.ai.run')}
      </button>
      {candidates.length === 0 && (
        <p className="text-xs text-stone-500">{t('keyInfo.ai.nothingMissing')}</p>
      )}
      <ErrorAlert title={t('aiTools.startFailed')} error={consent.error} />
      <ErrorAlert title={t('aiTools.actionFailed')} error={error} />

      {latest && (
        <div className="space-y-2" data-testid="ai-fill-result">
          <p className="flex flex-wrap items-center gap-2 text-xs text-stone-500">
            <AiBadge model={latest.model} />
          </p>
          {taskActive(latest) && <TaskProgress task={latest} label={t('keyInfo.ai.title')} />}
          {latest.status === 'failed' && (
            <Alert variant="error" title={t('aiTools.failedTitle')}>
              {t(taskErrorKey(latest.error_code))}
            </Alert>
          )}
          {latest.status === 'done' &&
            ((latest.result?.suggestions ?? []).length === 0 ? (
              <p className="text-sm text-stone-600">{t('keyInfo.ai.none')}</p>
            ) : (
              <ul className="space-y-2">
                {latest.result!.suggestions.map((suggestion) => (
                  <li
                    key={suggestion.id}
                    className="rounded-xl border border-stone-200 bg-white p-3"
                    data-testid="field-suggestion"
                  >
                    <p className="text-xs font-semibold text-stone-600">
                      {labelOf(suggestion.key)}
                    </p>
                    <p className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold break-words text-stone-900">
                        {suggestion.value}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          suggestion.verified ? SOURCE_STYLE.ai : SOURCE_STYLE.ai_inferred
                        }`}
                      >
                        {t(sourceKey(suggestion.verified ? 'ai' : 'ai_inferred'))}
                      </span>
                      {suggestion.page !== null && suggestion.page !== undefined && (
                        <PageLink page={suggestion.page} onLocate={onLocate} />
                      )}
                    </p>
                    {suggestion.evidence && (
                      <p className="mt-1 text-xs break-words text-stone-600">
                        <span className="font-semibold">{t('keyInfo.evidence')}</span>{' '}
                        <q>{suggestion.evidence}</q>
                      </p>
                    )}
                    {suggestion.status === 'pending' ? (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          onClick={() => void decide(suggestion, true)}
                          disabled={busy || deciding !== null}
                          aria-busy={deciding === suggestion.id}
                          className={SMALL_BUTTON}
                        >
                          <Check className="size-3.5" aria-hidden />{' '}
                          {t('aiTools.suggestion.accept')}
                        </button>
                        <button
                          type="button"
                          onClick={() => void decide(suggestion, false)}
                          disabled={busy || deciding !== null}
                          className={SMALL_BUTTON}
                        >
                          <X className="size-3.5" aria-hidden /> {t('aiTools.suggestion.reject')}
                        </button>
                      </div>
                    ) : (
                      <p className="mt-1 text-xs font-semibold text-stone-600">
                        {t(`aiTools.suggestion.${suggestion.status}`)}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            ))}
        </div>
      )}

      <ConsentDialog
        flow={consent.flow}
        status={status}
        pageCount={pageCount}
        sending={consent.sending}
        onAgree={consent.agree}
        onCancel={consent.cancel}
        onConfirm={() => void consent.confirm()}
      />
    </section>
  )
}
