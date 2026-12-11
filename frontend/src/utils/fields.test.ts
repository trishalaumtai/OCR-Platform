import { describe, expect, it } from 'vitest'
import { el, pageOf, resultOf, SAMPLE, TABLE_LATEX } from '../test/fixtures'
import type { FieldSuggestion } from '../types/aiTools'
import type { FieldValue, ReviewedField, ReviewedFields } from '../types/ocr'
import {
  acceptFieldSuggestion,
  addCustomField,
  cleanLineItemRows,
  correctionsOf,
  editedValues,
  emptyLineItemRow,
  fieldsForAi,
  hasTables,
  resultViews,
  sameValueTexts,
  userValue,
  viewOrDefault,
  withFieldValues,
  withLineItems,
  withoutCorrection,
} from './fields'

const docValue = (value: string, page = 0, element = 1): FieldValue => ({
  value,
  normalized: null,
  page,
  element,
  evidence: `Label: ${value}`,
  source: 'document',
})

const field = (key: string, values: FieldValue[], extra: Partial<ReviewedField> = {}) =>
  ({
    key,
    label: key,
    kind: 'text',
    multiple: false,
    status: values.length ? 'found' : 'missing',
    values,
    corrected: false,
    original_values: values,
    ...extra,
  }) satisfies ReviewedField

const reviewed = (items: ReviewedField[], extra: Partial<ReviewedFields> = {}): ReviewedFields => ({
  category: 'invoice',
  custom_fields: [],
  extracted_at: '2026-12-11T10:00:00Z',
  method: 'rules',
  items,
  line_items: null,
  ...extra,
})

describe('which result views are offered', () => {
  const noTables = resultOf([pageOf(0, [el('Title', 'Letter'), el('Text', 'Hello')])])

  it('shows Tables only when the result has a table', () => {
    expect(hasTables(SAMPLE)).toBe(true)
    expect(hasTables(noTables)).toBe(false)
    expect(resultViews(SAMPLE, null)).toEqual(['document', 'text', 'tables'])
    expect(resultViews(noTables, null)).toEqual(['document', 'text'])
    expect(
      resultViews(resultOf([pageOf(0, []), pageOf(1, [el('Table', TABLE_LATEX)])]), null),
    ).toContain('tables')
  })

  it('shows Key information only once fields exist', () => {
    expect(resultViews(noTables, undefined)).not.toContain('fields')
    expect(resultViews(noTables, reviewed([]))).toEqual(['document', 'text', 'fields'])
    expect(resultViews(SAMPLE, reviewed([]))).toEqual(['document', 'text', 'tables', 'fields'])
  })

  it('falls back to Document when the wanted view is not offered', () => {
    expect(viewOrDefault('fields', ['document', 'text'])).toBe('document')
    expect(viewOrDefault('tables', ['document', 'text'])).toBe('document')
    expect(viewOrDefault('fields', ['document', 'text', 'fields'])).toBe('fields')
    expect(viewOrDefault(undefined, ['document'])).toBe('document')
  })
})

describe('custom fields', () => {
  it('adds a trimmed label', () => {
    expect(addCustomField([], '  Student   ID ')).toEqual({ fields: ['Student ID'], problem: null })
  })

  it('refuses empty, too long, duplicate (any case) and the 21st', () => {
    expect(addCustomField([], '   ').problem?.key).toBe('keyInfo.custom.empty')
    expect(addCustomField([], 'x'.repeat(61)).problem?.key).toBe('keyInfo.custom.tooLong')
    expect(addCustomField(['Student ID'], 'student id').problem?.key).toBe(
      'keyInfo.custom.duplicate',
    )
    const twenty = Array.from({ length: 20 }, (_, i) => `F${i}`)
    expect(addCustomField(twenty, 'One more').problem?.key).toBe('keyInfo.custom.limit')
  })
})

describe('building field corrections', () => {
  const number = field('invoice_number', [docValue('INV-1')])
  const total = field('total_amount', [docValue('RM 10.00', 0, 4)], {
    corrected: true,
    values: [userValue('RM 12.00')],
  })
  const dates = field('dates', [docValue('1/3/2024')], { multiple: true })
  const fields = reviewed([number, total, dates], {
    line_items: {
      columns: ['description', 'quantity', 'unit_price', 'amount'],
      rows: [],
      source: 'document',
      corrected: false,
    },
  })

  it('rebuilds the corrections the server has (corrected fields only)', () => {
    expect(correctionsOf(fields)).toEqual({ total_amount: { values: [userValue('RM 12.00')] } })
  })

  it('changes one entry and keeps the others', () => {
    const base = correctionsOf(fields)
    const next = withFieldValues(base, 'invoice_number', [userValue('INV-2')])
    expect(Object.keys(next).sort()).toEqual(['invoice_number', 'total_amount'])
    expect(base).not.toHaveProperty('invoice_number') // never mutated
  })

  it('marks a field as not in the document with no values', () => {
    expect(withFieldValues({}, 'invoice_number', [])).toEqual({ invoice_number: { values: [] } })
  })

  it('resets a field by dropping its correction', () => {
    expect(withoutCorrection(correctionsOf(fields), 'total_amount')).toEqual({})
  })

  it('keeps unchanged values with their source and place; typed ones are the user’s', () => {
    const values = editedValues([docValue('a', 0, 1), docValue('b', 1, 2)], [' b ', 'c', '', 'a'])
    expect(values.map((v) => [v.value, v.source, v.page])).toEqual([
      ['b', 'document', 1],
      ['c', 'user', null],
      ['a', 'document', 0],
    ])
    expect(userValue('x')).toEqual({
      value: 'x',
      normalized: null,
      page: null,
      element: null,
      evidence: null,
      source: 'user',
    })
  })

  it('notices an edit that changes nothing', () => {
    expect(sameValueTexts([docValue('a')], [' a ', ''])).toBe(true)
    expect(sameValueTexts([docValue('a')], ['b'])).toBe(false)
  })

  it('replaces line items as a whole, cleaning blank cells and empty rows', () => {
    const rows = cleanLineItemRows([
      { ...emptyLineItemRow(), description: ' Pens ', quantity: '2', amount: '' },
      emptyLineItemRow(),
    ])
    expect(rows).toEqual([
      {
        description: 'Pens',
        quantity: '2',
        unit_price: null,
        amount: null,
        page: null,
        table: null,
      },
    ])
    expect(withLineItems({}, rows)).toEqual({ line_items: { rows } })
  })

  it('accepts an AI suggestion as "ai" when verified, "ai_inferred" when not', () => {
    const suggestion: FieldSuggestion = {
      id: 's1',
      key: 'invoice_number',
      value: ' INV-77 ',
      page: 1,
      evidence: 'Invoice no INV-77',
      verified: true,
      status: 'pending',
    }
    const accepted = acceptFieldSuggestion(fields, suggestion)
    expect(accepted?.invoice_number).toEqual({
      values: [
        {
          value: 'INV-77',
          normalized: null,
          page: 1,
          element: null,
          evidence: 'Invoice no INV-77',
          source: 'ai',
        },
      ],
    })
    // Existing corrections are kept (PUT replaces the whole map).
    expect(accepted?.total_amount).toEqual({ values: [userValue('RM 12.00')] })

    const inferred = acceptFieldSuggestion(fields, { ...suggestion, verified: false })
    expect((inferred!.invoice_number as { values: FieldValue[] }).values[0].source).toBe(
      'ai_inferred',
    )
  })

  it('adds an accepted suggestion to a field with several values', () => {
    const accepted = acceptFieldSuggestion(fields, {
      id: 's2',
      key: 'dates',
      value: '5/3/2024',
      page: 0,
      evidence: null,
      verified: false,
      status: 'pending',
    })
    expect(
      (accepted!.dates as { values: FieldValue[] }).values.map((v) => [v.value, v.source]),
    ).toEqual([
      ['1/3/2024', 'document'],
      ['5/3/2024', 'ai_inferred'],
    ])
  })

  it('ignores a suggestion for a field that no longer exists', () => {
    expect(
      acceptFieldSuggestion(fields, {
        id: 's3',
        key: 'gone',
        value: 'x',
        page: null,
        evidence: null,
        verified: false,
        status: 'pending',
      }),
    ).toBeNull()
  })

  it('asks the AI only about missing fields and custom fields', () => {
    const custom = field('custom:1', [docValue('S-1')], { label: 'Student ID' })
    const missing = field('due_date', [])
    expect(fieldsForAi(reviewed([number, missing, custom])).map((f) => f.key)).toEqual([
      'due_date',
      'custom:1',
    ])
  })
})
