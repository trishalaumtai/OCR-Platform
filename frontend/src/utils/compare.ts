/**
 * Pure helpers behind the Compare page: which documents can be compared, the page address, the
 * summary line, and how the server's comparison values are shown. The comparison itself is made
 * on the server (POST /api/ocr/compare); nothing here diffs text.
 */
import type { TFunction } from 'i18next'
import type { Comparison, DiffSegment, FieldChange, StoredDocument, TextChange } from '../types/ocr'

/** Only finished documents can be compared; newest first, as in My documents. */
export function comparableDocuments(documents: readonly StoredDocument[]): StoredDocument[] {
  return documents
    .filter((document) => document.status === 'done')
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
}

/** `/compare?first=…&second=…` (either may be left out). */
export function compareUrl(first?: string | null, second?: string | null): string {
  const query = new URLSearchParams()
  if (first) query.set('first', first)
  if (second) query.set('second', second)
  const text = query.toString()
  return text ? `/compare?${text}` : '/compare'
}

/** Both chosen, and not the same document. */
export function canCompare(first: string | null | undefined, second: string | null | undefined) {
  return Boolean(first && second && first !== second)
}

/**
 * "3 lines added, 1 removed, 2 changed, 40 unchanged · 1 number, 1 date and 2 structure
 * differences" in the current language.
 */
export function summaryText(t: TFunction, summary: Comparison['summary']): string {
  const lines = t('compare.summary.lines', {
    added: summary.added,
    removed: summary.removed,
    changed: summary.changed,
    unchanged: summary.unchanged,
  })
  const details = [
    t('compare.summary.numbers', { count: summary.numbers }),
    t('compare.summary.dates', { count: summary.dates }),
    t('compare.summary.structure', { count: summary.structure }),
  ].join(', ')
  return `${lines} · ${details}`
}

/** Lines that differ (added, removed or changed); unchanged runs are not counted. */
export function changedEntries(changes: readonly TextChange[]): number {
  return changes.filter((change) => change.op !== 'equal').length
}

/** The parts of a changed line as it was in the first document (unchanged + deleted text). */
export function firstSegments(segments: readonly DiffSegment[]): DiffSegment[] {
  return segments.filter((segment) => segment.op !== 'insert')
}

/** The parts of a changed line as it is in the second document (unchanged + inserted text). */
export function secondSegments(segments: readonly DiffSegment[]): DiffSegment[] {
  return segments.filter((segment) => segment.op !== 'delete')
}

/** A key information field's label in the interface language. */
export function fieldChangeLabel(field: Pick<FieldChange, 'key' | 'label'>, language: string) {
  if (typeof field.label === 'string') return field.label
  return (language === 'ms' ? field.label.ms : field.label.en) || field.label.en || field.key
}

/**
 * A structure value as text: counts as they are, lists of headings joined, and "none" for an empty
 * list or a missing value. Anything else the server may send is shown as plain text.
 */
export function structureValue(t: TFunction, value: unknown): string {
  if (value === null || value === undefined) return t('compare.none')
  if (Array.isArray(value)) {
    return value.length
      ? value.map((item) => structureValue(t, item)).join('; ')
      : t('compare.none')
  }
  if (typeof value === 'object') {
    const shape = value as { rows?: unknown; cols?: unknown }
    if (typeof shape.rows === 'number' && typeof shape.cols === 'number')
      return t('compare.shape', { rows: shape.rows, cols: shape.cols })
    return JSON.stringify(value)
  }
  return String(value)
}

/** Translation key of a structure kind ("Pages", "Headings", ...); unknown kinds use a generic one. */
export function structureKindKey(kind: string): string {
  return ['pages', 'headings', 'tables', 'pictures', 'formulas', 'table_shape'].includes(kind)
    ? `compare.structure.kinds.${kind}`
    : 'compare.structure.kinds.other'
}
