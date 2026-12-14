import { describe, expect, it } from 'vitest'
import i18n, {
  backendText,
  DEFAULT_LANGUAGE,
  errorText,
  goalLabel,
  LANGUAGE_STORAGE_KEY,
  readStoredLanguage,
  storeLanguage,
} from './i18n'
import en from './locales/en.json'
import ms from './locales/ms.json'

/** Every leaf key, with plural suffixes removed (Malay has one plural form, English two). */
function keys(tree: object, prefix = ''): string[] {
  return Object.entries(tree).flatMap(([key, value]) =>
    typeof value === 'object' && value !== null
      ? keys(value, `${prefix}${key}.`)
      : [`${prefix}${key}`.replace(/_(one|other)$/, '')],
  )
}

const tEn = i18n.getFixedT('en')
const tMs = i18n.getFixedT('ms')

describe('dictionaries', () => {
  it('Bahasa Melayu has every English key, and no extra keys outside "backend"', () => {
    const english = new Set(keys(en))
    const malay = new Set(keys(ms).filter((key) => !key.startsWith('backend.')))
    expect([...english].filter((key) => !malay.has(key))).toEqual([])
    expect([...malay].filter((key) => !english.has(key))).toEqual([])
  })

  it('keeps the same {{placeholders}} in both languages', () => {
    const placeholders = (text: string) => (text.match(/\{\{\w+\}\}/g) ?? []).sort()
    const flat = (tree: object, prefix = ''): [string, string][] =>
      Object.entries(tree).flatMap(([key, value]) =>
        typeof value === 'object' ? flat(value, `${prefix}${key}.`) : [[`${prefix}${key}`, value]],
      )
    const malay = new Map(flat(ms))
    for (const [key, english] of flat(en)) {
      const counterpart = malay.get(key) ?? malay.get(key.replace(/_one$/, '_other'))
      // A plural "one" form may spell out the number instead of using {{count}}.
      if (key.endsWith('_one')) continue
      expect(placeholders(counterpart ?? ''), key).toEqual(placeholders(english))
    }
  })

  it('translates the main workflow', () => {
    expect(tEn('upload.process')).toBe('Process document')
    expect(tMs('upload.process')).toBe('Proses dokumen')
    expect(tMs('assistant.title')).toBe('Pembantu AI')
    expect(tMs('assistant.consent.label')).toBe(
      'Benarkan pembantu menggunakan teks dokumen yang diekstrak',
    )
    expect(tMs('assistant.documentUsed')).toBe('Teks dokumen digunakan')
    expect(tMs('assistant.status.unavailable')).toBe('Pembantu AI tidak tersedia buat masa ini.')
  })

  it('states the retention period in the privacy notice, in both languages', () => {
    expect(tEn('privacy.notice', { hours: 24 })).toContain('kept for 24 hours')
    expect(tMs('privacy.notice', { hours: 24 })).toContain('disimpan selama 24 jam')
    expect(tEn('privacy.keep.body', { hours: 6 })).toContain('6 hours after upload')
    expect(tMs('privacy.keep.body', { hours: 6 })).toContain('6 jam selepas dimuat naik')
  })

  it('says where shared document text goes, for every assistant set-up', () => {
    for (const location of ['platform_server', 'other_server']) {
      expect(tEn(`assistant.consent.where.${location}`)).not.toContain('assistant.consent')
      expect(tMs(`assistant.consent.where.${location}`)).not.toContain('assistant.consent')
    }
  })

  it('makes no promises the prototype cannot keep (encryption, legal compliance)', () => {
    const texts = JSON.stringify([
      en.privacy,
      ms.privacy,
      en.assistant.consent,
      ms.assistant.consent,
      en.aiTools.consent,
      ms.aiTools.consent,
      en.pdfPassword,
      ms.pdfPassword,
    ])
    expect(texts).not.toMatch(
      /encrypt|end-to-end|GDPR|PDPA|HIPAA|ISO|complian|comply|confidential|disulitkan|pematuhan|patuh|sulit/i,
    )
  })

  it('uses English plurals and a single Malay form', () => {
    expect(tEn('textView.includes', { count: 1 })).toBe('Includes your 1 correction.')
    expect(tEn('textView.includes', { count: 3 })).toBe('Includes your 3 corrections.')
    expect(tMs('textView.includes', { count: 3 })).toBe('Termasuk 3 pembetulan anda.')
  })

  it('keeps technical identifiers untranslated', () => {
    expect(tMs('export.formats.json.label')).toContain('.json')
    expect(tMs('correction.formulaSource')).toContain('LaTeX')
    expect(tMs('upload.advanced.engines.auto')).toContain('nemotron-parse')
  })
})

describe('language preference', () => {
  const memory = (initial: Record<string, string> = {}) => {
    const data = { ...initial }
    return {
      data,
      getItem: (key: string) => data[key] ?? null,
      setItem: (key: string, value: string) => {
        data[key] = value
      },
    }
  }

  it('defaults to English, ignoring anything unsupported', () => {
    expect(DEFAULT_LANGUAGE).toBe('en')
    expect(readStoredLanguage(memory())).toBe('en')
    expect(readStoredLanguage(memory({ [LANGUAGE_STORAGE_KEY]: 'fr' }))).toBe('en')
    expect(readStoredLanguage(undefined)).toBe('en')
  })

  it('remembers Bahasa Melayu', () => {
    expect(readStoredLanguage(memory({ [LANGUAGE_STORAGE_KEY]: 'ms' }))).toBe('ms')
  })

  it('stores only the language code, under one key', () => {
    const storage = memory()
    storeLanguage('ms', storage)
    expect(storage.data).toEqual({ [LANGUAGE_STORAGE_KEY]: 'ms' })
  })

  it('survives storage that throws (private browsing)', () => {
    const broken = {
      getItem: () => {
        throw new Error('blocked')
      },
      setItem: () => {
        throw new Error('blocked')
      },
    }
    expect(readStoredLanguage(broken)).toBe('en')
    expect(() => storeLanguage('ms', broken)).not.toThrow()
  })
})

describe('text from the backend', () => {
  const goal = { id: 'tables', label: 'Tables to a spreadsheet' }

  it('shows the backend wording unchanged in English', () => {
    expect(goalLabel(tEn, 'en', goal)).toBe('Tables to a spreadsheet')
    expect(backendText(tEn, 'en', 'goals.tables.label', 'Backend label')).toBe('Backend label')
  })

  it('translates by id or code in Bahasa Melayu', () => {
    expect(goalLabel(tMs, 'ms', goal)).toBe('Jadual ke hamparan elektronik')
    expect(
      errorText(tMs, 'ms', { code: 'empty_file', message: 'The selected file is empty.' }),
    ).toBe('Fail yang dipilih kosong.')
    expect(errorText(tMs, 'ms', { code: 'ocr_service_failed', message: 'x' })).toBe(
      'Perkhidmatan OCR gagal memproses dokumen ini.',
    )
  })

  it('words limit errors itself, with the numbers and a local reset time', () => {
    const quota = {
      code: 'daily_page_quota_exceeded',
      message: 'English from the backend',
      details: {
        limit: 100,
        used: 96,
        requested: 8,
        remaining: 4,
        resets_at: '2026-12-10T00:00:00Z',
      },
    }
    const en = errorText(tEn, 'en', quota)
    const ms = errorText(tMs, 'ms', quota)
    expect(en).toMatch(
      /^This document has 8 pages, but only 4 of today's 100 pages are left\. Your allowance resets at .+\.$/,
    )
    expect(ms).toMatch(/^Dokumen ini mempunyai 8 halaman, tetapi hanya 4 daripada 100 halaman/)
    expect(en).not.toContain('English from the backend')
    expect(
      errorText(tEn, 'en', {
        code: 'user_rate_limited',
        message: 'x',
        details: { retry_after_seconds: 42 },
      }),
    ).toContain('about 42 seconds')
    // Without details (an older backend), the backend's own text is used.
    expect(errorText(tEn, 'en', { code: 'service_busy', message: 'Busy.' })).toBe('Busy.')
  })

  it('words the upload, queue and batch limits with their numbers', () => {
    const batchPages = {
      code: 'batch_limit_exceeded',
      message: 'x',
      details: { kind: 'batch_pages' as const, limit: 500, current: 480 },
    }
    expect(errorText(tEn, 'en', batchPages)).toBe(
      'This batch would have more than 500 pages (it already has 480). Start a new batch for the rest.',
    )
    expect(errorText(tMs, 'ms', batchPages)).toMatch(/^Kelompok ini akan melebihi 500 halaman/)
    expect(
      errorText(tEn, 'en', {
        code: 'too_many_pages',
        message: 'x',
        details: { limit: 50, pages: 51 },
      }),
    ).toContain('51 pages; the limit is 50')
    expect(
      errorText(tEn, 'en', { code: 'queue_full', message: 'x', details: { limit: 20, open: 20 } }),
    ).toContain('20 documents waiting')
    expect(
      errorText(tEn, 'en', {
        code: 'image_too_large',
        message: 'x',
        details: { limit_megapixels: 90, megapixels: null },
      }),
    ).toContain('far too large (the limit is 90 million pixels)')
  })

  it('falls back to the backend text for unknown ids and codes', () => {
    expect(goalLabel(tMs, 'ms', { id: 'new_goal', label: 'New goal' })).toBe('New goal')
    expect(errorText(tMs, 'ms', { code: 'brand_new_error', message: 'Raw' })).toBe('Raw')
  })

  it('has a Malay message for every backend and client error code', () => {
    const codes = [
      // backend/app (PlatformError codes)
      'empty_file',
      'file_too_large',
      'unsupported_file_type',
      'media_type_mismatch',
      'file_content_mismatch',
      'file_damaged',
      'ocr_service_failed',
      'ocr_service_timeout',
      'ocr_service_unreachable',
      'ocr_service_auth_failed',
      'ocr_service_rejected_document',
      'invalid_ocr_response',
      'live_service_not_configured',
      'expert_options_disabled',
      'invalid_request',
      'internal_error',
      'http_error',
      'assistant_disabled',
      'assistant_unreachable',
      'assistant_not_configured',
      'assistant_model_missing',
      'assistant_timeout',
      'assistant_failed',
      'assistant_invalid_response',
      'message_too_long',
      // sign-in and limits (backend/app/services/identity.py, limits.py, page_count.py)
      'auth_required',
      'account_disabled',
      'login_failed',
      'origin_not_allowed',
      'page_count_unknown',
      'daily_page_quota_exceeded',
      'active_job_limit_exceeded',
      'user_rate_limited',
      'ip_rate_limited',
      'service_busy',
      'login_rate_limited',
      'assistant_rate_limited',
      // frontend (services/api.ts, sessionReducer.ts)
      'network_error',
      'timeout',
      'invalid_response',
      'unexpected',
      // background jobs
      'job_not_found',
      'ocr_job_failed',
      // queue, batches and retries (routes/ocr.py, services/limits.py, page_count.py)
      'too_many_uploads',
      'queue_full',
      'too_many_pages',
      'image_too_large',
      'batch_limit_exceeded',
      'batch_not_found',
      'retry_limit_reached',
      'retry_too_soon',
      'not_retryable',
      'job_interrupted',
      'file_missing',
      // goals and exports (routes/ocr.py, routes/exports.py)
      'goal_unavailable',
      'export_unavailable',
      'invalid_export_format',
      'export_limit',
      'export_not_ready',
      'export_not_found',
      'export_too_many_documents',
      'export_empty',
      'job_not_done',
      'rate_limited',
      // key information and AI document tools (Priority 1)
      'consent_required',
      'ai_limit',
      'document_too_long',
      'ai_task_not_found',
      'fields_not_extracted',
      'interrupted',
      'assistant_disabled',
      // password-protected PDFs
      'pdf_password_required',
      'pdf_password_incorrect',
      // comparing documents (Priority 2)
      'same_document',
    ]
    const missing = codes.filter((code) => !i18n.exists(`backend.errors.${code}`, { lng: 'ms' }))
    expect(missing).toEqual([])
  })
})
