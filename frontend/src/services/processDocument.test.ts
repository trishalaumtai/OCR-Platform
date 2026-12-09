import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, processDocument, processTimeoutMs } from './api'

const file = new File(['%PDF-1.7'], 'a.pdf', { type: 'application/pdf' })
const request = { goal: 'editable_copy' as const }

const goodBody = {
  status: 'completed',
  source: 'mock',
  simulated: true,
  job_id: 'job-1',
  uploaded_file: { filename: 'a.pdf' },
  result: { page_count: 1, pages: [{ elements: [] }], warnings: [] },
}

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

function stubFetch(impl: (init?: RequestInit) => Promise<Response>) {
  const fetchMock = vi.fn((_url: string, init?: RequestInit) => impl(init))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

/** A fetch that never answers until its signal aborts, like a slow server. */
function hangingFetch(init?: RequestInit) {
  return new Promise<Response>((_, reject) => {
    init?.signal?.addEventListener('abort', () =>
      reject(new DOMException('The operation was aborted.', 'AbortError')),
    )
  })
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  const error = await promise.then(
    () => null,
    (e: unknown) => e,
  )
  expect(error).toBeInstanceOf(ApiError)
  return error as ApiError
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('processDocument', () => {
  it('sends the file and goal as multipart form data and returns the result', async () => {
    const fetchMock = stubFetch(async () => jsonResponse(200, goodBody))
    const result = await processDocument(file, {
      goal: 'tables',
      mockScenario: 'table',
      expert: { mode: 'auto', describe_pictures: false, engine: undefined },
    })
    expect(result.status).toBe('completed')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toMatch(/\/ocr\/process$/)
    // The session cookie identifies this browser's stored documents.
    expect(init?.credentials).toBe('include')
    const form = init?.body as FormData
    expect(form.get('document')).toBeInstanceOf(File)
    expect(form.get('goal')).toBe('tables')
    expect(form.get('mock_scenario')).toBe('table')
    expect(form.get('mode')).toBe('auto')
    expect(form.get('describe_pictures')).toBe('false')
    expect(form.has('engine')).toBe(false) // unset advanced values are not sent
  })

  it('turns "backend not running" into a network error', async () => {
    stubFetch(() => Promise.reject(new TypeError('Failed to fetch')))
    const error = await failure(processDocument(file, request))
    expect([error.status, error.code, error.isNetworkError]).toEqual([0, 'network_error', true])
    expect(error.message).toMatch(/Cannot reach the platform backend/)
  })

  it('keeps the backend error code, message and simulated flag', async () => {
    stubFetch(async () =>
      jsonResponse(502, {
        error: { code: 'ocr_service_failed', message: 'Simulated failure', simulated: true },
      }),
    )
    const error = await failure(processDocument(file, request))
    expect([error.status, error.code, error.message, error.simulated]).toEqual([
      502,
      'ocr_service_failed',
      'Simulated failure',
      true,
    ])
  })

  it('handles an error page that is not JSON', async () => {
    stubFetch(async () => new Response('<html>Bad gateway</html>', { status: 502 }))
    const error = await failure(processDocument(file, request))
    expect([error.status, error.code]).toEqual([502, 'http_error'])
  })

  it('rejects a 200 response in an unexpected format', async () => {
    stubFetch(async () => jsonResponse(200, { hello: 'world' }))
    const error = await failure(processDocument(file, request))
    expect(error.code).toBe('invalid_response')
  })

  it('rejects a 200 response that is not JSON at all', async () => {
    stubFetch(async () => new Response('not json', { status: 200 }))
    const error = await failure(processDocument(file, request))
    expect(error.code).toBe('invalid_response')
  })

  it('stops waiting after the timeout with a clear message', async () => {
    vi.useFakeTimers()
    stubFetch(hangingFetch)
    const pending = failure(processDocument(file, request, { timeoutMs: 5000 }))
    await vi.advanceTimersByTimeAsync(5000)
    const error = await pending
    expect([error.status, error.code]).toEqual([0, 'timeout'])
    expect(error.message).toMatch(/No response after 5 seconds/)
  })

  it('rejects with an AbortError (not an ApiError) when the user cancels', async () => {
    stubFetch(hangingFetch)
    const controller = new AbortController()
    const pending = processDocument(file, request, { signal: controller.signal, timeoutMs: 60_000 })
    controller.abort()
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('processTimeoutMs', () => {
  it('waits the backend OCR timeout plus a 30 s grace period', () => {
    expect(processTimeoutMs(120, null)).toBe(150_000)
    expect(processTimeoutMs(300, null)).toBe(330_000)
  })

  it('falls back to the backend default when it is not reported', () => {
    expect(processTimeoutMs(undefined, null)).toBe(150_000)
    expect(processTimeoutMs(0, null)).toBe(150_000)
  })

  it('lets VITE_PROCESS_TIMEOUT_SECONDS override it', () => {
    expect(processTimeoutMs(120, 600)).toBe(600_000)
  })
})

describe('processDocument: long documents (background jobs)', () => {
  const job = (status: 'queued' | 'running') => ({
    status,
    job_id: 'mock-job-1',
    source: 'mock',
    simulated: true,
    poll_url: '/api/ocr/jobs/mock-job-1',
  })

  it('polls the job until the result arrives, reporting each status', async () => {
    const answers = [
      jsonResponse(202, job('queued')),
      jsonResponse(202, job('running')),
      jsonResponse(200, goodBody),
    ]
    const fetchMock = stubFetch(async () => answers.shift()!)
    const seen: string[] = []
    const result = await processDocument(file, request, {
      pollIntervalMs: 1,
      onJobStatus: (status) => seen.push(status),
    })
    expect(result.status).toBe('completed')
    expect(seen).toEqual(['queued', 'running'])
    const urls = fetchMock.mock.calls.map(([url]) => url)
    expect(urls[0]).toMatch(/\/ocr\/process$/)
    expect(urls.slice(1)).toEqual([
      expect.stringMatching(/\/ocr\/jobs\/mock-job-1$/),
      expect.stringMatching(/\/ocr\/jobs\/mock-job-1$/),
    ])
  })

  it('the upload timeout does not cut off a long job', async () => {
    const answers = [jsonResponse(202, job('queued'))]
    stubFetch(
      async () =>
        answers.shift() ??
        (await new Promise((r) => setTimeout(() => r(jsonResponse(200, goodBody)), 60))),
    )
    const result = await processDocument(file, request, { timeoutMs: 20, pollIntervalMs: 1 })
    expect(result.status).toBe('completed')
  })

  it('reports a failed job with its code', async () => {
    const answers = [
      jsonResponse(202, job('queued')),
      jsonResponse(502, { error: { code: 'ocr_job_failed', message: 'failed', simulated: false } }),
    ]
    stubFetch(async () => answers.shift()!)
    const error = await failure(processDocument(file, request, { pollIntervalMs: 1 }))
    expect(error.code).toBe('ocr_job_failed')
  })

  it('stops polling when cancelled', async () => {
    const fetchMock = stubFetch(async () => jsonResponse(202, job('running')))
    const controller = new AbortController()
    const pending = processDocument(file, request, {
      signal: controller.signal,
      pollIntervalMs: 50,
      onJobStatus: () => controller.abort(),
    })
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
