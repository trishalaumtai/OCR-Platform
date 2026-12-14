import { describe, expect, it } from 'vitest'
import i18n from '../i18n/i18n'
import { ApiError } from '../services/api'
import type { ExportAvailability, ExportJob, GoalInfo, StoredDocument } from '../types/ocr'
import { EXPORT_FORMATS } from '../types/ocr'
import {
  BATCH_EXPORT_FORMATS,
  completedIds,
  exportErrorText,
  exportOptions,
  exportProgress,
  exportProgressText,
  goalAvailable,
  orderGoals,
  pruneSelection,
  reasonKey,
  suggestedFormats,
} from './exportOptions'

const tEn = i18n.getFixedT('en')
const tMs = i18n.getFixedT('ms')

const allAvailable: ExportAvailability[] = EXPORT_FORMATS.map((format) => ({
  format,
  available: true,
  reason: null,
}))
const without = (reasons: Record<string, string>): ExportAvailability[] =>
  allAvailable.map((e) =>
    e.format in reasons ? { ...e, available: false, reason: reasons[e.format] } : e,
  )

describe('export menu options', () => {
  it('lists the eight main formats, then the three under "More formats"', () => {
    const options = exportOptions(allAvailable, [])
    expect(options.map((o) => o.format)).toEqual([
      'docx',
      'pdf',
      'xlsx',
      'txt',
      'md',
      'csv',
      'json',
      'html',
      'tex',
      'jsonl',
      'images',
    ])
    expect(options.filter((o) => o.more).map((o) => o.format)).toEqual(['tex', 'jsonl', 'images'])
  })

  it('handles the extra formats like the others (availability and reasons)', () => {
    const options = exportOptions(without({ images: 'no_images', tex: 'no_text' }), ['docx'])
    const byFormat = Object.fromEntries(options.map((o) => [o.format, o.unavailable]))
    expect(byFormat.images).toBe('export.reasons.no_images')
    expect(byFormat.tex).toBe('export.reasons.no_text')
    expect(byFormat.jsonl).toBeNull()
    // A backend that does not list the new formats yet: they are offered, and it explains a refusal.
    const older = allAvailable.filter((e) => !['tex', 'jsonl', 'images'].includes(e.format))
    expect(
      exportOptions(older, [])
        .filter((o) => o.more)
        .every((o) => !o.unavailable),
    ).toBe(true)
  })

  it('recommends the first of the goal formats that is available', () => {
    const recommended = (exports: ExportAvailability[], goal: GoalInfo['export_formats']) =>
      exportOptions(exports, goal)
        .filter((o) => o.recommended)
        .map((o) => o.format)
    expect(recommended(allAvailable, ['docx', 'md', 'html', 'json'])).toEqual(['docx'])
    expect(
      recommended(without({ xlsx: 'no_tables', csv: 'no_tables' }), ['xlsx', 'csv', 'json']),
    ).toEqual(['json'])
    expect(recommended(without({ pdf: 'original_missing' }), ['pdf'])).toEqual([])
    expect(recommended(allAvailable, [])).toEqual([])
  })

  it('disables unavailable formats with a translated reason', () => {
    const options = exportOptions(
      without({ xlsx: 'no_tables', pdf: 'no_positions', html: 'something_new' }),
      ['docx'],
    )
    const byFormat = Object.fromEntries(options.map((o) => [o.format, o.unavailable]))
    expect(byFormat.xlsx).toBe('export.reasons.no_tables')
    expect(byFormat.pdf).toBe('export.reasons.no_positions')
    expect(byFormat.html).toBe('export.reasons.unknown')
    expect(byFormat.docx).toBeNull()
    for (const key of Object.values(byFormat)) {
      if (key) {
        expect(tEn(key)).not.toBe(key)
        expect(tMs(key)).not.toBe(key)
      }
    }
  })

  it('offers everything when an older backend sends no availability', () => {
    expect(exportOptions(undefined, ['docx']).every((o) => o.unavailable === null)).toBe(true)
  })

  it('offers nothing while the document is still processing', () => {
    const options = exportOptions(allAvailable, ['docx'], { processing: true })
    expect(options.every((o) => o.unavailable === 'export.reasons.processing')).toBe(true)
    expect(options.some((o) => o.recommended)).toBe(false)
  })

  it('has a translated label and hint for every format', () => {
    for (const format of EXPORT_FORMATS) {
      for (const t of [tEn, tMs]) {
        expect(t(`export.formats.${format}.label`)).not.toContain('export.formats')
        expect(t(`export.formats.${format}.hint`)).not.toContain('export.formats')
      }
    }
    for (const reason of [
      'no_tables',
      'no_text',
      'no_positions',
      'original_missing',
      'unsupported_source',
      'table_not_found',
      'no_images',
    ]) {
      expect(reasonKey(reason)).toBe(`export.reasons.${reason}`)
    }
  })
})

describe('export errors', () => {
  it('names the reason when the server cannot make a format', () => {
    const error = new ApiError(422, 'export_unavailable', 'x', {
      format: 'xlsx',
      reason: 'no_tables',
    })
    expect(exportErrorText(tEn, 'en', error)).toBe('No tables were found')
    expect(exportErrorText(tMs, 'ms', error)).toBe('Tiada jadual ditemui')
  })

  it('says a document is still processing, and falls back to the usual error text', () => {
    expect(exportErrorText(tEn, 'en', new ApiError(409, 'job_not_done', 'x'))).toMatch(
      /Still processing/,
    )
    expect(exportErrorText(tEn, 'en', new ApiError(429, 'rate_limited', 'Slow down.'))).toBe(
      'Slow down.',
    )
    expect(exportErrorText(tEn, 'en', new Error('boom'))).toBe(tEn('export.failed'))
  })
})

describe('goal cards', () => {
  const goal = (id: GoalInfo['id'], extra: Partial<GoalInfo> = {}): GoalInfo => ({
    id,
    label: id,
    description: '',
    result_view: 'document',
    export_formats: [],
    describe_pictures: false,
    include_crops: false,
    available: true,
    unavailable_reason: null,
    ...extra,
  })

  it('shows the goals in the agreed order, unknown ones last', () => {
    const shuffled = [
      goal('accessible'),
      goal('tables'),
      { ...goal('editable_copy'), id: 'future_goal' as GoalInfo['id'] },
      goal('key_information'),
      goal('text_only'),
      goal('searchable_pdf'),
      goal('editable_copy'),
    ]
    expect(orderGoals(shuffled).map((g) => g.id)).toEqual([
      'editable_copy',
      'text_only',
      'searchable_pdf',
      'tables',
      'key_information',
      'accessible',
      'future_goal',
    ])
  })

  it('lists the suggested formats by name, in the current language', () => {
    expect(suggestedFormats(tEn, ['docx', 'md', 'html', 'json'])).toBe(
      'Word · Markdown · HTML · JSON',
    )
    expect(suggestedFormats(tEn, ['txt', 'md', 'docx'])).toBe('Plain text · Markdown · Word')
    expect(suggestedFormats(tMs, ['txt', 'pdf'])).toBe('Teks biasa · PDF')
    expect(suggestedFormats(tEn, [])).toBe('')
  })

  it('treats a goal as available unless the backend says otherwise', () => {
    expect(goalAvailable(goal('key_information', { available: false }))).toBe(false)
    expect(goalAvailable({} as GoalInfo)).toBe(true)
  })

  it('has Malay names for every goal', () => {
    for (const id of [
      'editable_copy',
      'text_only',
      'searchable_pdf',
      'tables',
      'key_information',
      'accessible',
    ]) {
      expect(i18n.exists(`backend.goals.${id}.label`, { lng: 'ms' }), id).toBe(true)
      expect(i18n.exists(`backend.goals.${id}.description`, { lng: 'ms' }), id).toBe(true)
    }
    expect(tMs('backend.goals.editable_copy.label')).toBe('Dokumen boleh disunting')
  })
})

describe('ZIP exports', () => {
  const job = (extra: Partial<ExportJob>): ExportJob => ({
    export_id: 'e1',
    status: 'running',
    format: 'docx',
    batch_id: null,
    total: 10,
    completed: 0,
    failed: 0,
    skipped: 0,
    created_at: '2026-12-11T10:00:00Z',
    expires_at: '2026-12-12T10:00:00Z',
    download_url: null,
    error_code: null,
    ...extra,
  })

  it('counts exported, failed and skipped documents as progress (never more than the total)', () => {
    expect(exportProgress(job({ completed: 3, failed: 1, skipped: 2 }))).toEqual({
      handled: 6,
      total: 10,
    })
    expect(exportProgress(job({ completed: 12 }))).toEqual({ handled: 10, total: 10 })
  })

  it('words the progress as "N of M documents", with failed and skipped counts', () => {
    expect(exportProgressText(tEn, job({ status: 'queued' }))).toBe('Waiting to start')
    expect(exportProgressText(tEn, job({ completed: 3 }))).toBe('3 of 10 documents')
    expect(exportProgressText(tEn, job({ total: 1, completed: 1, status: 'done' }))).toBe(
      '1 of 1 document',
    )
    expect(
      exportProgressText(tEn, job({ completed: 7, failed: 1, skipped: 2, status: 'done' })),
    ).toBe('10 of 10 documents · 1 failed · 2 skipped')
    expect(exportProgressText(tMs, job({ completed: 3 }))).toBe('3 daripada 10 dokumen')
  })

  it('offers every batch format with a name in both languages', () => {
    expect(BATCH_EXPORT_FORMATS).toEqual([
      'docx',
      'pdf',
      'xlsx',
      'txt',
      'md',
      'json',
      'html',
      'csv',
      'tex',
      'jsonl',
      'images',
    ])
    for (const format of BATCH_EXPORT_FORMATS) {
      expect(tEn(`export.short.${format}`)).not.toContain('export.short')
      expect(tMs(`export.short.${format}`)).not.toContain('export.short')
    }
  })

  it('selects only completed documents', () => {
    const doc = (job_id: string, status: StoredDocument['status']) =>
      ({ job_id, status }) as StoredDocument
    const documents = [
      doc('a', 'done'),
      doc('b', 'processing'),
      doc('c', 'done'),
      doc('d', 'failed'),
    ]
    expect(completedIds(documents)).toEqual(['a', 'c'])
    expect([...pruneSelection(new Set(['a', 'b', 'gone']), documents)]).toEqual(['a'])
  })
})
