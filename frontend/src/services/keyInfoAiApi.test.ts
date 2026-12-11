import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  API_BASE_URL,
  ApiError,
  createBatch,
  deleteAiTask,
  extractFields,
  getAiTask,
  listAiTasks,
  processDocument,
  saveFieldCorrections,
  setAiSuggestionStatus,
  startAiTask,
  uploadToBatch,
} from './api'
import type { AiTaskRequest } from '../types/aiTools'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function stub(...answers: Response[]) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => answers.shift()!)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const call = (fetchMock: ReturnType<typeof stub>, index = 0) => {
  const [url, init] = fetchMock.mock.calls[index] as [string, RequestInit | undefined]
  return { url, method: init?.method ?? 'GET', init, body: init?.body }
}

const fields = {
  category: 'invoice',
  custom_fields: ['Student ID'],
  extracted_at: '2026-12-11T10:00:00Z',
  method: 'rules',
  items: [],
  line_items: null,
}

const task = {
  v: 1,
  id: 't1',
  job_id: 'job 1',
  tool: 'summary',
  status: 'queued',
  language: 'en',
  params: { length: 'short' },
  created_at: '2026-12-11T10:00:00Z',
  updated_at: '2026-12-11T10:00:00Z',
  started_at: null,
  finished_at: null,
  expires_at: null,
  progress: { done: 0, total: 0 },
  result: null,
  error_code: null,
  model: null,
  pages_used: [],
}

const completed = {
  status: 'completed',
  job_id: 'job-1',
  uploaded_file: { filename: 'a.pdf' },
  result: { page_count: 1, pages: [{ elements: [] }], warnings: [] },
}

const pdf = new File(['%PDF-1.7'], 'a.pdf', { type: 'application/pdf' })
const png = new File(['png'], 'scan.png', { type: 'image/png' })

afterEach(() => vi.unstubAllGlobals())

describe('key information API', () => {
  it('extracts with the category and custom fields', async () => {
    const fetchMock = stub(json(200, fields))
    const answer = await extractFields('job 1', {
      category: 'invoice',
      custom_fields: ['Student ID'],
    })
    const { url, method, body } = call(fetchMock)
    expect(url).toBe(`${API_BASE_URL}/ocr/jobs/job%201/fields/extract`)
    expect(method).toBe('POST')
    expect(JSON.parse(String(body))).toEqual({ category: 'invoice', custom_fields: ['Student ID'] })
    expect(answer.category).toBe('invoice')
  })

  it('replaces the field corrections as a whole', async () => {
    const fetchMock = stub(json(200, fields))
    const corrections = {
      invoice_number: {
        values: [
          {
            value: 'INV-9',
            normalized: null,
            page: null,
            element: null,
            evidence: null,
            source: 'user' as const,
          },
        ],
      },
      total_amount: { values: [] },
    }
    await saveFieldCorrections('job-1', corrections)
    const { url, method, body } = call(fetchMock)
    expect(url).toBe(`${API_BASE_URL}/ocr/jobs/job-1/fields/corrections`)
    expect(method).toBe('PUT')
    expect(JSON.parse(String(body))).toEqual({ corrections })
  })

  it('turns "fields not extracted" into an ApiError with its code', async () => {
    stub(json(409, { error: { code: 'fields_not_extracted', message: 'No fields.' } }))
    const error = await saveFieldCorrections('job-1', {}).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).code).toBe('fields_not_extracted')
  })

  it('sends the key-information form fields only with that goal', async () => {
    const fetchMock = stub(json(200, completed), json(200, completed))
    const request = { category: 'receipt' as const, custom_fields: ['Table no', 'Server'] }
    await processDocument(pdf, { goal: 'key_information', fields: request })
    const form = call(fetchMock, 0).body as FormData
    expect(form.get('field_category')).toBe('receipt')
    expect(form.getAll('custom_field')).toEqual(['Table no', 'Server'])

    await processDocument(pdf, { goal: 'text_only', fields: request })
    const other = call(fetchMock, 1).body as FormData
    expect(other.has('field_category')).toBe(false)
    expect(other.has('custom_field')).toBe(false)
  })

  it('adds the batch fields only for a key-information batch', async () => {
    const fetchMock = stub(json(201, {}), json(201, {}))
    const request = { category: 'invoice' as const, custom_fields: ['PO ref'] }
    await createBatch({ goal: 'key_information', planned_documents: 2, fields: request })
    expect(JSON.parse(String(call(fetchMock, 0).body))).toEqual({
      goal: 'key_information',
      planned_documents: 2,
      field_category: 'invoice',
      custom_fields: ['PO ref'],
    })
    await createBatch({ goal: 'tables', planned_documents: 1, fields: request })
    expect(JSON.parse(String(call(fetchMock, 1).body))).toEqual({
      goal: 'tables',
      planned_documents: 1,
    })
  })
})

describe('AI document tools API', () => {
  const request: AiTaskRequest = {
    tool: 'summary',
    consent: true,
    language: 'ms',
    params: { length: 'short' },
  }

  it('starts a task with consent, the language and the tool options', async () => {
    const fetchMock = stub(json(202, task))
    const answer = await startAiTask('job 1', request)
    const { url, method, body } = call(fetchMock)
    expect(url).toBe(`${API_BASE_URL}/ocr/jobs/job%201/ai`)
    expect(method).toBe('POST')
    expect(JSON.parse(String(body))).toEqual(request)
    expect(answer.id).toBe('t1')
  })

  it('never sends a request without consent', async () => {
    const fetchMock = stub(json(202, task))
    const unconsented = { ...request, consent: false } as unknown as AiTaskRequest
    const error = await startAiTask('job-1', unconsented).catch((e: unknown) => e)
    expect((error as ApiError).code).toBe('consent_required')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('lists, reads and deletes tasks', async () => {
    const fetchMock = stub(json(200, [task]), json(200, task), new Response(null, { status: 204 }))
    expect(await listAiTasks('job-1')).toHaveLength(1)
    expect((await getAiTask('job-1', 't/1')).id).toBe('t1')
    await deleteAiTask('job-1', 't1')
    expect(call(fetchMock, 0).url).toBe(`${API_BASE_URL}/ocr/jobs/job-1/ai`)
    expect(call(fetchMock, 1).url).toBe(`${API_BASE_URL}/ocr/jobs/job-1/ai/t%2F1`)
    expect(call(fetchMock, 2)).toMatchObject({
      url: `${API_BASE_URL}/ocr/jobs/job-1/ai/t1`,
      method: 'DELETE',
    })
  })

  it('records a decision on one suggestion', async () => {
    const fetchMock = stub(json(200, task))
    await setAiSuggestionStatus('job-1', 't1', 's2', 'accepted')
    const { url, method, body } = call(fetchMock)
    expect(url).toBe(`${API_BASE_URL}/ocr/jobs/job-1/ai/t1/suggestions/s2`)
    expect(method).toBe('POST')
    expect(JSON.parse(String(body))).toEqual({ status: 'accepted' })
  })

  it('reports the AI limit and a gone task by code', async () => {
    stub(
      json(429, { error: { code: 'ai_limit', message: 'Too many.' } }),
      json(404, { error: { code: 'ai_task_not_found', message: 'Gone.' } }),
    )
    expect(((await startAiTask('job-1', request).catch((e) => e)) as ApiError).code).toBe(
      'ai_limit',
    )
    expect(((await getAiTask('job-1', 'x').catch((e) => e)) as ApiError).code).toBe(
      'ai_task_not_found',
    )
  })
})

describe('PDF passwords in uploads', () => {
  it('sends pdf_password with a PDF when one was given', async () => {
    const fetchMock = stub(json(200, completed))
    await processDocument(pdf, { goal: 'editable_copy', pdfPassword: 's3cret' })
    expect((call(fetchMock).body as FormData).get('pdf_password')).toBe('s3cret')
  })

  it('never sends a password with other files, or when none was given', async () => {
    const fetchMock = stub(json(200, completed), json(200, completed), json(202, completed))
    await processDocument(png, { goal: 'editable_copy', pdfPassword: 's3cret' })
    await processDocument(pdf, { goal: 'editable_copy' })
    await uploadToBatch(png, 'b1', { idempotencyKey: 'k', pdfPassword: 's3cret' })
    for (let i = 0; i < 3; i++) {
      expect((call(fetchMock, i).body as FormData).has('pdf_password')).toBe(false)
    }
  })

  it('sends it with a batch PDF retried with a password', async () => {
    const fetchMock = stub(json(202, { status: 'queued', job_id: 'j', poll_url: '' }))
    await uploadToBatch(pdf, 'b1', { idempotencyKey: 'k', pdfPassword: 'pw' })
    expect((call(fetchMock).body as FormData).get('pdf_password')).toBe('pw')
  })
})
