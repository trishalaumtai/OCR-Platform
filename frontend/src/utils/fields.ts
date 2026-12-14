/**
 * Pure helpers behind key information: which result views to offer, the user's own fields, and
 * building the field corrections that PUT /fields/corrections stores.
 *
 * The rule output (`original_values`) is never changed. Every edit is a correction stored beside
 * it, and PUT replaces the whole map, so each edit starts from the corrections the server already
 * has (`correctionsOf`) and changes one entry.
 */
import type { TFunction } from 'i18next'
import type { Message } from '../i18n/i18n'
import {
  LINE_ITEM_COLUMNS,
  MAX_CUSTOM_FIELD_CHARS,
  MAX_CUSTOM_FIELDS,
  type CheckboxCorrections,
  type FieldCorrections,
  type FormCheckbox,
  type FieldSource,
  type FieldValue,
  type LineItemRow,
  type OcrResult,
  type ResultView,
  type ReviewedField,
  type ReviewedFields,
} from '../types/ocr'
import type { FieldSuggestion } from '../types/aiTools'

// ── Result views ──────────────────────────────────────────────────────────

/** True when any page has a Table element. */
export function hasTables(result: OcrResult): boolean {
  return result.pages.some((page) => page.elements.some((element) => element.type === 'Table'))
}

/**
 * The review page's views, in tab order: Document and Text always; Tables only when the result
 * has a table; Key information only once it has been extracted.
 */
export function resultViews(
  result: OcrResult,
  fields: ReviewedFields | null | undefined,
): ResultView[] {
  const views: ResultView[] = ['document', 'text']
  if (hasTables(result)) views.push('tables')
  if (fields) views.push('fields')
  return views
}

/** The view to show: the wanted one if it is offered, else Document. */
export function viewOrDefault(wanted: ResultView | null | undefined, views: ResultView[]) {
  return wanted && views.includes(wanted) ? wanted : 'document'
}

// ── The user's own fields ────────────────────────────────────────────────

/** One label as the server stores it: inner whitespace collapsed, trimmed. */
export function normaliseLabel(label: string): string {
  return label.split(/\s+/).filter(Boolean).join(' ')
}

/**
 * Adding a custom field: the new list, or why it cannot be added (empty, too long, a duplicate
 * ignoring case, or the limit reached).
 */
export function addCustomField(
  current: readonly string[],
  label: string,
): { fields: string[]; problem: null } | { fields: null; problem: Message } {
  const clean = normaliseLabel(label)
  if (!clean) return { fields: null, problem: { key: 'keyInfo.custom.empty' } }
  if (clean.length > MAX_CUSTOM_FIELD_CHARS)
    return {
      fields: null,
      problem: { key: 'keyInfo.custom.tooLong', values: { max: MAX_CUSTOM_FIELD_CHARS } },
    }
  if (current.some((existing) => existing.toLocaleLowerCase() === clean.toLocaleLowerCase()))
    return { fields: null, problem: { key: 'keyInfo.custom.duplicate', values: { name: clean } } }
  if (current.length >= MAX_CUSTOM_FIELDS)
    return {
      fields: null,
      problem: { key: 'keyInfo.custom.limit', values: { max: MAX_CUSTOM_FIELDS } },
    }
  return { fields: [...current, clean], problem: null }
}

// ── Labels ───────────────────────────────────────────────────────────────

/** A field's label in the interface language (custom fields keep the user's own label). */
export function fieldLabel(t: TFunction, field: Pick<ReviewedField, 'key' | 'label'>): string {
  if (field.key.startsWith('custom:')) return field.label
  return t(`keyInfo.labels.${field.key}`, { defaultValue: field.label })
}

/** Translation key of a value's source ("From the document", "Entered by you", ...). */
export function sourceKey(source: FieldSource): string {
  return `keyInfo.sources.${source}`
}

// ── Corrections ──────────────────────────────────────────────────────────

/**
 * The corrections the server currently has, rebuilt from the reviewed fields: corrected fields,
 * corrected line items and corrected checkboxes (each kept, so saving one change never drops
 * another).
 */
export function correctionsOf(fields: ReviewedFields): FieldCorrections {
  const corrections: FieldCorrections = {}
  for (const item of fields.items) {
    if (item.corrected) corrections[item.key] = { values: item.values }
  }
  if (fields.line_items?.corrected) corrections.line_items = { rows: fields.line_items.rows }
  const boxes = checkboxCorrectionsOf(fields)
  if (Object.keys(boxes).length > 0) corrections.checkboxes = boxes
  return corrections
}

/** The checkbox corrections the server has: every box the user changed, with its state. */
export function checkboxCorrectionsOf(fields: ReviewedFields): CheckboxCorrections {
  const boxes: CheckboxCorrections = {}
  for (const box of fields.checkboxes ?? []) {
    if (box.corrected) boxes[box.id] = { checked: box.checked }
  }
  return boxes
}

/**
 * Corrections after the user ticks or unticks one box. Setting it back to what was read removes
 * its correction (and an empty "checkboxes" entry is left out).
 */
export function withCheckbox(
  fields: ReviewedFields,
  box: Pick<FormCheckbox, 'id' | 'checked' | 'original_checked' | 'corrected'>,
  checked: boolean,
): FieldCorrections {
  const corrections = correctionsOf(fields)
  const boxes = { ...checkboxCorrectionsOf(fields) }
  const original = box.original_checked ?? (box.corrected ? !box.checked : box.checked)
  if (checked === original) delete boxes[box.id]
  else boxes[box.id] = { checked }
  const { checkboxes: _old, ...rest } = corrections
  return Object.keys(boxes).length > 0 ? { ...rest, checkboxes: boxes } : rest
}

/**
 * Checkboxes grouped by their question, groups in the order they first appear and boxes in
 * reading order. Boxes without a question share one group (null).
 */
export function checkboxGroups(
  boxes: readonly FormCheckbox[],
): { group: string | null; boxes: FormCheckbox[] }[] {
  const groups = new Map<string | null, FormCheckbox[]>()
  for (const box of boxes) {
    const group = box.group?.trim() || null
    const list = groups.get(group)
    if (list) list.push(box)
    else groups.set(group, [box])
  }
  return [...groups].map(([group, list]) => ({ group, boxes: list }))
}

/** Corrections with one field's values replaced. `[]` means "not in the document". */
export function withFieldValues(
  corrections: FieldCorrections,
  key: string,
  values: FieldValue[],
): FieldCorrections {
  return { ...corrections, [key]: { values } }
}

/** Corrections without one entry (back to what the rules found). */
export function withoutCorrection(corrections: FieldCorrections, key: string): FieldCorrections {
  const { [key]: _removed, ...rest } = corrections
  return rest
}

/** Corrections with the line-item rows replaced as a whole. */
export function withLineItems(
  corrections: FieldCorrections,
  rows: LineItemRow[],
): FieldCorrections {
  return { ...corrections, line_items: { rows } }
}

/** A value the user typed: it has no place in the document, so no page, element or evidence. */
export function userValue(text: string): FieldValue {
  return {
    value: text,
    normalized: null,
    page: null,
    element: null,
    evidence: null,
    source: 'user',
  }
}

/**
 * The values after an edit. A value whose text did not change keeps its source and place in the
 * document; anything new or changed becomes the user's own value. Blank entries are dropped.
 */
export function editedValues(
  previous: readonly FieldValue[],
  texts: readonly string[],
): FieldValue[] {
  const unused = [...previous]
  const values: FieldValue[] = []
  for (const raw of texts) {
    const text = raw.trim()
    if (!text) continue
    const same = unused.findIndex((value) => value.value === text)
    if (same >= 0) {
      values.push(unused[same])
      unused.splice(same, 1)
    } else {
      values.push(userValue(text))
    }
  }
  return values
}

/** True when the edit would change nothing (same texts in the same order). */
export function sameValueTexts(values: readonly FieldValue[], texts: readonly string[]): boolean {
  const cleaned = texts.map((text) => text.trim()).filter(Boolean)
  return cleaned.length === values.length && cleaned.every((text, i) => values[i].value === text)
}

/**
 * Accepting an AI suggestion for a field: the corrections with its value added (a field with
 * several values) or set (one value). Source "ai" when the evidence was found on the page, else
 * "ai_inferred". Null when the field no longer exists.
 */
export function acceptFieldSuggestion(
  fields: ReviewedFields,
  suggestion: FieldSuggestion,
): FieldCorrections | null {
  const field = fields.items.find((item) => item.key === suggestion.key)
  if (!field) return null
  const value: FieldValue = {
    value: suggestion.value.trim(),
    normalized: null,
    page: suggestion.page ?? null,
    element: null,
    evidence: suggestion.evidence ?? null,
    source: suggestion.verified ? 'ai' : 'ai_inferred',
  }
  const values = field.multiple
    ? [...field.values.filter((v) => v.value !== value.value), value]
    : [value]
  return withFieldValues(correctionsOf(fields), field.key, values)
}

/** An empty line-item row the user adds (it has no table in the document). */
export function emptyLineItemRow(): LineItemRow {
  return {
    description: null,
    quantity: null,
    unit_price: null,
    amount: null,
    page: null,
    table: null,
  }
}

/** Rows as the user leaves them: cells trimmed (blank = null), rows with no cell at all dropped. */
export function cleanLineItemRows(rows: readonly LineItemRow[]): LineItemRow[] {
  return rows
    .map((row) => {
      const cleaned = { ...row }
      for (const column of LINE_ITEM_COLUMNS) {
        const text = row[column]?.trim() ?? ''
        cleaned[column] = text ? text : null
      }
      return cleaned
    })
    .filter((row) => LINE_ITEM_COLUMNS.some((column) => row[column] !== null))
}

/** Fields the AI can be asked about: missing ones, and the user's own fields. */
export function fieldsForAi(fields: ReviewedFields): ReviewedField[] {
  return fields.items.filter((item) => item.status === 'missing' || item.key.startsWith('custom:'))
}
