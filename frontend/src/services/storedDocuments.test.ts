import { afterEach, describe, expect, it, vi } from 'vitest'
import { responseOf, SAMPLE } from '../test/fixtures'
import {
  ApiError,
  deleteDocument,
  getDocument,
  getDocumentFile,
  listDocuments,
  saveCorrections,
} from './api'

const stored = responseOf(SAMPLE)

function stub(...answers: Response[]) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => answers.shift()!)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

afterEach(() => vi.unstubAllGlobals())

describe('stored documents', () => {
  it('lists this browser’s documents with the session cookie', async () => {
    const fetchMock = stub(json(200, []))
    expect(await listDocuments()).toEqual([])
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toMatch(/\/ocr\/jobs$/)
    expect(init?.credentials).toBe('include')
  })

  it('loads a stored result, waiting while it is still processing', async () => {
    const running = { status: 'running', job_id: 'job-1', source: 'mock', simulated: true }
    const fetchMock = stub(json(202, running), json(200, stored))
    const statuses: string[] = []
    const result = await getDocument('job-1', {
      pollIntervalMs: 1,
      onJobStatus: (s) => statuses.push(s),
    })
    expect(result.job_id).toBe('job-1')
    expect(statuses).toEqual(['running'])
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      expect.stringMatching(/\/ocr\/jobs\/job-1$/),
      expect.stringMatching(/\/ocr\/jobs\/job-1$/),
    ])
  })

  it('reports a deleted or expired document as job_not_found', async () => {
    stub(json(404, { error: { code: 'job_not_found', message: 'gone', simulated: false } }))
    const error = await getDocument('job-1').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).code).toBe('job_not_found')
  })

  it('downloads the original file under its uploaded name', async () => {
    const fetchMock = stub(new Response('%PDF-1.7', { status: 200 }))
    const file = await getDocumentFile(stored)
    expect([file.name, file.type, await file.text()]).toEqual([
      'Invoice March.pdf',
      'application/pdf',
      '%PDF-1.7',
    ])
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/ocr\/jobs\/job-1\/file$/)
  })

  it('deletes, and saves corrections as JSON (204, no body)', async () => {
    const fetchMock = stub(new Response(null, { status: 200 }), new Response(null, { status: 204 }))
    await deleteDocument('job-1')
    await saveCorrections('job-1', { '0:1': 'Fixed' }, { keepalive: true })
    const [[deleteUrl, deleteInit], [putUrl, putInit]] = fetchMock.mock.calls
    expect([deleteUrl, deleteInit?.method]).toEqual([
      expect.stringMatching(/\/ocr\/jobs\/job-1$/),
      'DELETE',
    ])
    expect(putUrl).toMatch(/\/ocr\/jobs\/job-1\/corrections$/)
    expect(putInit?.method).toBe('PUT')
    expect(putInit?.keepalive).toBe(true)
    expect(JSON.parse(putInit?.body as string)).toEqual({ corrections: { '0:1': 'Fixed' } })
  })

  it('encodes job ids in the path', async () => {
    const fetchMock = stub(new Response(null, { status: 204 }))
    await saveCorrections('a/../b', {})
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/ocr\/jobs\/a%2F..%2Fb\/corrections$/)
  })
})
