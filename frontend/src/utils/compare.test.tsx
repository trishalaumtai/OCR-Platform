import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ConsentDialog } from '../components/ai/ConsentDialog'
import { ExplanationView } from '../components/compare/CompareExplanation'
import { CompareResults } from '../components/compare/CompareResults'
import i18n from '../i18n/i18n'
import { compareDocuments } from '../services/api'
import type { AssistantStatus } from '../types/assistant'
import type { Comparison, StoredDocument } from '../types/ocr'
import {
  canCompare,
  comparableDocuments,
  compareUrl,
  fieldChangeLabel,
  firstSegments,
  secondSegments,
  structureKindKey,
  structureValue,
  summaryText,
} from './compare'

const tEn = i18n.getFixedT('en')
const tMs = i18n.getFixedT('ms')

const doc = (job_id: string, status: StoredDocument['status'], created_at: string) =>
  ({ job_id, status, created_at, filename: `${job_id}.pdf` }) as StoredDocument

const comparison = (extra: Partial<Comparison> = {}): Comparison => ({
  v: 1,
  first: {
    job_id: 'a',
    name: 'invoice-v1.pdf',
    pages: 2,
    goal: 'editable_copy',
    completed_at: null,
  },
  second: {
    job_id: 'b',
    name: 'invoice-v2.pdf',
    pages: 2,
    goal: 'editable_copy',
    completed_at: null,
  },
  identical: false,
  summary: { added: 1, removed: 1, changed: 1, unchanged: 5, numbers: 1, dates: 0, structure: 1 },
  changes: [
    { op: 'equal', count: 5 },
    {
      op: 'changed',
      first: { page: 0, text: 'Total RM 100.00' },
      second: { page: 0, text: 'Total RM 120.00' },
      segments: [
        { op: 'equal', text: 'Total RM ' },
        { op: 'delete', text: '100.00' },
        { op: 'insert', text: '120.00' },
      ],
    },
    { op: 'added', second: { page: 1, text: 'Delivery fee RM 20.00' } },
    { op: 'removed', first: { page: 1, text: 'Old heading' } },
  ],
  numbers: [
    {
      first: '100.00',
      second: '120.00',
      first_page: 0,
      second_page: 0,
      context: 'Total RM 120.00',
    },
  ],
  dates: [],
  structure: [{ kind: 'headings', first: ['Old heading'], second: [], detail: null }],
  fields: null,
  truncated: false,
  ...extra,
})

describe('choosing documents to compare', () => {
  it('offers only finished documents, newest first', () => {
    const list = comparableDocuments([
      doc('old', 'done', '2026-12-01T00:00:00Z'),
      doc('busy', 'processing', '2026-12-03T00:00:00Z'),
      doc('new', 'done', '2026-12-02T00:00:00Z'),
      doc('bad', 'failed', '2026-12-04T00:00:00Z'),
    ])
    expect(list.map((d) => d.job_id)).toEqual(['new', 'old'])
  })

  it('builds the page address and needs two different documents', () => {
    expect(compareUrl('a b')).toBe('/compare?first=a+b')
    expect(compareUrl('a', 'b')).toBe('/compare?first=a&second=b')
    expect(compareUrl()).toBe('/compare')
    expect(canCompare('a', 'b')).toBe(true)
    expect(canCompare('a', 'a')).toBe(false)
    expect(canCompare('a', '')).toBe(false)
    expect(canCompare(null, 'b')).toBe(false)
  })
})

describe('showing a comparison', () => {
  it('summarises the counts in both languages', () => {
    const summary = comparison().summary
    expect(summaryText(tEn, summary)).toBe(
      'Lines: 1 added, 1 removed, 1 changed, 5 unchanged · 1 number differs, 0 dates differ, 1 structure difference',
    )
    expect(summaryText(tMs, summary)).toContain('Baris: 1 ditambah')
  })

  it('splits a changed line into its before and after parts', () => {
    const { segments } = comparison().changes[1] as Extract<
      Comparison['changes'][number],
      { op: 'changed' }
    >
    expect(
      firstSegments(segments)
        .map((s) => s.text)
        .join(''),
    ).toBe('Total RM 100.00')
    expect(
      secondSegments(segments)
        .map((s) => s.text)
        .join(''),
    ).toBe('Total RM 120.00')
  })

  it('shows structure values and field labels as text', () => {
    expect(structureValue(tEn, 3)).toBe('3')
    expect(structureValue(tEn, ['A', 'B'])).toBe('A; B')
    expect(structureValue(tEn, [])).toBe('none')
    expect(structureValue(tMs, null)).toBe('tiada')
    expect(structureValue(tEn, { rows: 3, cols: 4 })).toBe('3 rows × 4 columns')
    expect(structureKindKey('table_shape')).toBe('compare.structure.kinds.table_shape')
    expect(tEn(structureKindKey('brand_new'), { kind: 'brand_new' })).toBe('brand_new')
    const field = { key: 'total_amount', label: { en: 'Total amount', ms: 'Jumlah' } }
    expect(fieldChangeLabel(field, 'ms')).toBe('Jumlah')
    expect(fieldChangeLabel(field, 'en')).toBe('Total amount')
    expect(fieldChangeLabel({ key: 'custom:1', label: 'Student ID' }, 'ms')).toBe('Student ID')
  })

  it('labels every change in words, never by colour alone, and marks words with <ins>/<del>', () => {
    const html = renderToStaticMarkup(<CompareResults comparison={comparison()} />)
    expect(html).toContain('5 unchanged lines')
    expect(html).toContain('Added')
    expect(html).toContain('Removed')
    expect(html).toContain('Changed')
    expect(html).toMatch(/<del[^>]*>.*100\.00.*<\/del>/)
    expect(html).toMatch(/<ins[^>]*>.*120\.00.*<\/ins>/)
    expect(html).toContain('Delivery fee RM 20.00')
    expect(html).toContain('role="tablist"')
    expect(html).toContain('Numbers (1)')
    expect(html).not.toContain('Key information (')
    expect(html).not.toContain('Identical')
  })

  it('says when the documents are identical, and when the comparison was cut short', () => {
    const html = renderToStaticMarkup(
      <CompareResults
        comparison={comparison({
          identical: true,
          truncated: true,
          changes: [{ op: 'equal', count: 3 }],
          fields: [],
        })}
      />,
    )
    expect(html).toContain('Identical')
    expect(html).toContain('Comparison shortened')
    expect(html).toContain('No text changes.')
    expect(html).toContain('Key information (0)')
  })
})

describe('AI explanation of the differences', () => {
  const status: AssistantStatus = {
    enabled: true,
    available: true,
    mode: 'live',
    provider: 'ollama',
    model: 'qwen3',
    reason: null,
    max_message_chars: 2000,
    max_context_chars: 12000,
    model_location: 'platform_server',
  }

  it('asks for consent, saying both documents and the differences are sent', () => {
    const html = renderToStaticMarkup(
      <ConsentDialog
        flow={{
          phase: 'asking',
          draft: { tool: 'compare', params: { other: 'b' } },
          agreed: false,
        }}
        status={status}
        pageCount={2}
        sending={false}
        onAgree={() => {}}
        onCancel={() => {}}
        onConfirm={() => {}}
      />,
    )
    expect(html).toContain('Explain the differences')
    expect(html).toContain(
      'the recognised text of both documents and the list of differences between them.',
    )
    expect(html).not.toMatch(/<input[^>]*checked/)
  })

  it('shows the overview and each difference with its importance in words and its pages', () => {
    const html = renderToStaticMarkup(
      <ExplanationView
        result={{
          overview: 'The total went up.',
          differences: [
            { text: 'Total changed', first_pages: [0], second_pages: [0, 1], importance: 'high' },
          ],
        }}
      />,
    )
    expect(html).toContain('The total went up.')
    expect(html).toContain('Important')
    expect(html).toContain('First document: page 1')
    expect(html).toContain('Second document: page 1, 2')
    expect(
      renderToStaticMarkup(<ExplanationView result={{ overview: 'Same.', differences: [] }} />),
    ).toContain('The AI did not list any differences.')
  })
})

describe('compare request', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('posts both ids and returns the comparison', async () => {
    const fetchMock = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(JSON.stringify(comparison()), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const result = await compareDocuments('a', 'b')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toMatch(/\/ocr\/compare$/)
    expect(init?.method).toBe('POST')
    expect(JSON.parse(init?.body as string)).toEqual({ first: 'a', second: 'b' })
    expect(result.summary.changed).toBe(1)
  })

  it('rejects with the server code, worded in Malay', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({ error: { code: 'same_document', message: 'Same document.' } }),
            { status: 422, headers: { 'content-type': 'application/json' } },
          ),
      ),
    )
    await expect(compareDocuments('a', 'a')).rejects.toMatchObject({ code: 'same_document' })
    expect(tMs('backend.errors.same_document')).toBe(
      'Pilih dua dokumen yang berbeza untuk dibandingkan.',
    )
  })
})
