import { afterEach, describe, expect, it, vi } from 'vitest'
import type { BatchFile } from '../utils/batchPlan'
import { getUploads, resetBatchUploads, startBatchUpload } from './batchUploads'

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json', ...headers },
  })

function file(name: string): BatchFile {
  return { id: name, file: new File(['x'], name), pages: 1, counting: false, problem: null }
}

const batch = {
  batch_id: 'b1',
  goal: 'text_only',
  planned_documents: 3,
  documents: 0,
  pages: 0,
  size_bytes: 0,
  counts: { queued: 0, processing: 0, done: 0, failed: 0 },
  finished: false,
  simulated: true,
  created_at: '',
  expires_at: '',
}

afterEach(() => {
  vi.unstubAllGlobals()
  resetBatchUploads()
})

async function settled(batchId: string) {
  await vi.waitFor(() => expect(getUploads(batchId)?.done).toBe(true), { timeout: 3000 })
}

describe('batch uploads', () => {
  it('creates the batch, sends the files two at a time, then says the uploads are finished', async () => {
    let inFlight = 0
    let most = 0
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push(`${init?.method ?? 'GET'} ${url.replace(/^.*\/api/, '')}`)
        if (url.endsWith('/ocr/batches')) return json(201, batch)
        if (url.endsWith('/uploads-finished')) return json(200, { ...batch, finished: true })
        inFlight++
        most = Math.max(most, inFlight)
        await new Promise((resolve) => setTimeout(resolve, 5))
        inFlight--
        const form = init?.body as FormData
        expect(form.get('batch_id')).toBe('b1')
        expect(new Headers(init?.headers).get('Idempotency-Key')).toMatch(/^batch-b1-/)
        return json(202, {
          status: 'queued',
          job_id: `job-${calls.length}`,
          source: 'mock',
          simulated: true,
          poll_url: '',
        })
      }),
    )
    const batchId = await startBatchUpload([file('a.pdf'), file('b.pdf'), file('c.pdf')], {
      goal: 'text_only',
      concurrency: 2,
    })
    expect(batchId).toBe('b1')
    await settled(batchId)
    expect(most).toBe(2)
    expect(getUploads(batchId)?.items.map((i) => i.state)).toEqual([
      'accepted',
      'accepted',
      'accepted',
    ])
    expect(calls[0]).toBe('POST /ocr/batches')
    expect(calls.filter((c) => c === 'POST /ocr/process')).toHaveLength(3)
    await vi.waitFor(() => expect(calls.at(-1)).toBe('POST /ocr/batches/b1/uploads-finished'))
  })

  it('waits and sends a file again (same key) when the server says too many uploads', async () => {
    const keys: string[] = []
    let first = true
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/ocr/batches')) return json(201, batch)
        if (url.endsWith('/uploads-finished')) return json(200, batch)
        keys.push(new Headers(init?.headers).get('Idempotency-Key') ?? '')
        if (first) {
          first = false
          return json(
            429,
            {
              error: {
                code: 'too_many_uploads',
                message: 'Busy',
                simulated: false,
                details: { retry_after_seconds: 0 },
              },
            },
            { 'retry-after': '0' },
          )
        }
        return json(202, {
          status: 'queued',
          job_id: 'job-1',
          source: 'mock',
          simulated: true,
          poll_url: '',
        })
      }),
    )
    const batchId = await startBatchUpload([file('a.pdf')], { goal: 'text_only' })
    await settled(batchId)
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
    expect(getUploads(batchId)?.items[0]).toMatchObject({ state: 'accepted', jobId: 'job-1' })
  })

  it('records a refusal and carries on with the other files', async () => {
    let n = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/ocr/batches')) return json(201, batch)
        if (url.endsWith('/uploads-finished')) return json(200, batch)
        n++
        return n === 1
          ? json(422, {
              error: {
                code: 'too_many_pages',
                message: 'Too many pages',
                simulated: false,
                details: { limit: 50, pages: 60 },
              },
            })
          : json(202, {
              status: 'queued',
              job_id: `job-${n}`,
              source: 'mock',
              simulated: true,
              poll_url: '',
            })
      }),
    )
    const batchId = await startBatchUpload([file('big.pdf'), file('ok.pdf')], {
      goal: 'text_only',
      concurrency: 1,
    })
    await settled(batchId)
    const [refused, accepted] = getUploads(batchId)!.items
    expect(refused).toMatchObject({ state: 'refused', error: { code: 'too_many_pages' } })
    expect(accepted.state).toBe('accepted')
  })
})
