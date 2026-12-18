import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  createExport,
  deleteExport,
  exportDownloadUrl,
  fetchExport,
  filenameFromDisposition,
  getExport,
  listExports,
} from './api'

function stub(...answers: Response[]) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => answers.shift()!)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const exportJob = {
  export_id: 'exp-1',
  status: 'queued',
  format: 'docx',
  batch_id: null,
  total: 2,
  completed: 0,
  failed: 0,
  skipped: 0,
  created_at: '2026-12-11T10:00:00Z',
  expires_at: '2026-12-12T10:00:00Z',
  download_url: null,
  error_code: null,
}

afterEach(() => vi.unstubAllGlobals())

describe('filenameFromDisposition', () => {
  it('prefers the UTF-8 filename* over the plain filename', () => {
    expect(
      filenameFromDisposition(
        `attachment; filename="invoice-ocr.docx"; filename*=UTF-8''r%C3%A9sum%C3%A9%20v2-ocr.docx`,
        'x',
      ),
    ).toBe('résumé v2-ocr.docx')
  })

  it('falls back to the plain filename, then to the default', () => {
    expect(filenameFromDisposition('attachment; filename="a b.csv"', 'x')).toBe('a b.csv')
    expect(filenameFromDisposition('attachment; filename=plain.txt', 'x')).toBe('plain.txt')
    expect(filenameFromDisposition('attachment', 'fallback.zip')).toBe('fallback.zip')
    expect(filenameFromDisposition(null, 'fallback.zip')).toBe('fallback.zip')
  })

  it('never returns a path', () => {
    expect(filenameFromDisposition(`attachment; filename*=UTF-8''..%2F..%2Fevil.txt`, 'x')).toBe(
      'evil.txt',
    )
  })
})

describe('single-document exports', () => {
  it('asks the server for the format (and table) with the session cookie', async () => {
    const fetchMock = stub(
      new Response('a,b\r\n', {
        status: 200,
        headers: { 'content-disposition': `attachment; filename*=UTF-8''inv-ocr-table-2.csv` },
      }),
    )
    const file = await fetchExport('job 1', 'csv', 2)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toMatch(/\/ocr\/jobs\/job%201\/export\?format=csv&language=en&table=2$/)
    expect(init?.credentials).toBe('include')
    expect(file.filename).toBe('inv-ocr-table-2.csv')
    expect(await file.blob.text()).toBe('a,b\r\n')
  })

  it('omits the table when not given and names the file when the server does not', async () => {
    const fetchMock = stub(new Response('{}', { status: 200 }))
    const file = await fetchExport('job-1', 'json')
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/export\?format=json&language=en$/)
    expect(file.filename).toBe('document-ocr.json')
  })

  it('turns a refusal into an ApiError with the reason', async () => {
    stub(
      json(422, {
        error: {
          code: 'export_unavailable',
          message: 'No tables.',
          details: { format: 'xlsx', reason: 'no_tables' },
        },
      }),
    )
    const error = await fetchExport('job-1', 'xlsx').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).code).toBe('export_unavailable')
    expect((error as ApiError).details?.reason).toBe('no_tables')
  })
})

describe('ZIP exports', () => {
  it('starts an export of chosen documents or a whole batch', async () => {
    const fetchMock = stub(json(202, exportJob), json(202, { ...exportJob, batch_id: 'b1' }))
    expect((await createExport({ format: 'docx', job_ids: ['a', 'b'] })).export_id).toBe('exp-1')
    await createExport({ format: 'images', batch_id: 'b1' })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toMatch(/\/ocr\/exports$/)
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      format: 'docx',
      job_ids: ['a', 'b'],
      language: 'en',
      style: 'professional',
      repeats: 'leave_out',
    })
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({
      format: 'images',
      batch_id: 'b1',
      language: 'en',
      style: 'professional',
      repeats: 'leave_out',
    })
  })

  it('reports the active-export limit', async () => {
    stub(json(429, { error: { code: 'export_limit', message: 'Too many exports.' } }))
    const error = await createExport({ format: 'docx', job_ids: ['a'] }).catch((e: unknown) => e)
    expect((error as ApiError).code).toBe('export_limit')
  })

  it('lists, reads and deletes exports', async () => {
    const fetchMock = stub(
      json(200, [exportJob]),
      json(200, [exportJob]),
      json(200, exportJob),
      new Response(null, { status: 204 }),
    )
    expect(await listExports()).toHaveLength(1)
    await listExports('batch 1')
    expect((await getExport('exp-1')).status).toBe('queued')
    await deleteExport('exp-1')
    const calls = fetchMock.mock.calls.map(([url, init]) => [url, init?.method ?? 'GET'])
    expect(calls).toEqual([
      [expect.stringMatching(/\/ocr\/exports$/), 'GET'],
      [expect.stringMatching(/\/ocr\/exports\?batch_id=batch\+1$/), 'GET'],
      [expect.stringMatching(/\/ocr\/exports\/exp-1$/), 'GET'],
      [expect.stringMatching(/\/ocr\/exports\/exp-1$/), 'DELETE'],
    ])
  })

  it('knows where a finished ZIP is downloaded', () => {
    expect(exportDownloadUrl('exp/1')).toMatch(/\/ocr\/exports\/exp%2F1\/download$/)
  })
})
