import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  canRetryWithPassword,
  getUploads,
  resetBatchUploads,
  retryWithPassword,
  skipLockedFiles,
  startBatchUpload,
} from '../services/batchUploads'
import {
  canProcessWith,
  isPasswordError,
  NO_PASSWORD,
  passwordFor,
  passwordReducer,
  passwordToSend,
  pdfFailure,
  showPasswordField,
  withServerError,
  type PasswordAction,
} from './pdfPassword'

const pdf = new File(['%PDF'], 'locked.pdf', { type: 'application/pdf' })
const other = new File(['%PDF'], 'other.pdf', { type: 'application/pdf' })
const png = new File(['png'], 'scan.png', { type: 'image/png' })
const run = (...actions: PasswordAction[]) => actions.reduce(passwordReducer, NO_PASSWORD)

describe('PDF password on the upload page', () => {
  it('asks for a password only for a locked PDF, and blocks Process until unlocked', () => {
    const plain = run({ type: 'file', file: pdf })
    expect(showPasswordField(plain)).toBe(false)
    expect(canProcessWith(plain)).toBe(true)

    const locked = run({ type: 'file', file: pdf }, { type: 'locked', file: pdf })
    expect(showPasswordField(locked)).toBe(true)
    expect(canProcessWith(locked)).toBe(false)

    const unlocked = passwordReducer(locked, { type: 'unlocked', file: pdf, password: 'pw' })
    expect(showPasswordField(unlocked)).toBe(false)
    expect(canProcessWith(unlocked)).toBe(true)
  })

  it('shows "incorrect" when the password does not open the PDF', () => {
    const wrong = run({ type: 'locked', file: pdf }, { type: 'incorrect', file: pdf })
    expect(wrong.problem).toBe('incorrect')
    expect(showPasswordField(wrong)).toBe(true)
  })

  it('sends the password only for the unlocked encrypted PDF it was entered for', () => {
    const unlocked = run(
      { type: 'locked', file: pdf },
      { type: 'unlocked', file: pdf, password: 'pw' },
    )
    expect(passwordToSend(unlocked, pdf)).toBe('pw')
    expect(passwordToSend(unlocked, other)).toBeUndefined()
    expect(passwordToSend(run({ type: 'file', file: pdf }), pdf)).toBeUndefined()
    // A non-PDF never gets one, even if a state claims so.
    const odd = run({ type: 'unlocked', file: png, password: 'pw' })
    expect(passwordToSend(odd, png)).toBeUndefined()
  })

  it('forgets the password after the upload, and when the file changes or is removed', () => {
    const unlocked = run(
      { type: 'locked', file: pdf },
      { type: 'unlocked', file: pdf, password: 'pw' },
    )
    const uploaded = passwordReducer(unlocked, { type: 'uploaded' })
    expect(uploaded.password).toBeNull()
    expect(showPasswordField(uploaded)).toBe(true) // asked again for another try
    expect(passwordReducer(unlocked, { type: 'file', file: other })).toEqual({
      ...NO_PASSWORD,
      file: other,
    })
    expect(passwordReducer(unlocked, { type: 'file', file: null }).password).toBeNull()
    expect(passwordFor(unlocked, other).password).toBeNull()
  })

  it('shows the field when the server answers pdf_password_required or _incorrect', () => {
    const plain = passwordFor(NO_PASSWORD, pdf)
    expect(showPasswordField(withServerError(plain, 'pdf_password_required'))).toBe(true)
    const incorrect = withServerError(plain, 'pdf_password_incorrect')
    expect(showPasswordField(incorrect)).toBe(true)
    expect(incorrect.problem).toBe('incorrect')
    expect(showPasswordField(withServerError(plain, 'ocr_service_failed'))).toBe(false)
    // The same through the reducer.
    expect(
      showPasswordField(run({ type: 'serverError', file: pdf, code: 'pdf_password_required' })),
    ).toBe(true)
    // A new password typed for the next try is kept.
    const ready = run({ type: 'unlocked', file: pdf, password: 'new' })
    expect(withServerError(ready, 'pdf_password_incorrect').password).toBe('new')
  })

  it('reads PDF.js failures', () => {
    expect(pdfFailure({ name: 'PasswordException', code: 1 })).toBe('password')
    expect(pdfFailure({ name: 'PasswordException', code: 2 })).toBe('password_incorrect')
    expect(pdfFailure({ name: 'InvalidPDFException' })).toBe('damaged')
    expect(pdfFailure(new Error('x'))).toBe('other')
    expect(isPasswordError('pdf_password_required')).toBe(true)
    expect(isPasswordError('invalid_request')).toBe(false)
  })
})

describe('PDF password in a batch', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    resetBatchUploads()
  })

  const json = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

  it('waits for the password of a refused PDF, sends it once, then finishes the batch', async () => {
    const sent: { password: string | null; key: string | null }[] = []
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push(url.replace(/^.*\/api/, ''))
        if (url.endsWith('/ocr/batches')) return json(201, { batch_id: 'b1' })
        if (url.endsWith('/uploads-finished')) return json(200, { batch_id: 'b1' })
        const form = init?.body as FormData
        const password = form.get('pdf_password') as string | null
        sent.push({ password, key: new Headers(init?.headers).get('Idempotency-Key') })
        if (password === 'right') return json(202, { status: 'queued', job_id: 'j1', poll_url: '' })
        return json(422, {
          error: {
            code: password ? 'pdf_password_incorrect' : 'pdf_password_required',
            message: 'Password.',
          },
        })
      }),
    )
    const batchId = await startBatchUpload(
      [{ id: 'f1', file: pdf, pages: 1, counting: false, problem: null }],
      { goal: 'text_only' },
    )
    await vi.waitFor(() => expect(getUploads(batchId)?.done).toBe(true))
    const state = getUploads(batchId)!
    expect(state.awaitingPasswords).toBe(true)
    expect(canRetryWithPassword(batchId, state.items[0])).toBe(true)
    expect(calls).not.toContain('/ocr/batches/b1/uploads-finished')

    await retryWithPassword(batchId, 'f1', 'wrong')
    expect(getUploads(batchId)!.items[0].error?.code).toBe('pdf_password_incorrect')
    await retryWithPassword(batchId, 'f1', 'right')
    expect(getUploads(batchId)!.items[0].state).toBe('accepted')
    expect(sent.map((s) => s.password)).toEqual([null, 'wrong', 'right'])
    expect(new Set(sent.map((s) => s.key)).size).toBe(3)
    expect(calls.at(-1)).toBe('/ocr/batches/b1/uploads-finished')
    expect(canRetryWithPassword(batchId, getUploads(batchId)!.items[0])).toBe(false)
  })

  it('can skip the locked PDFs so the batch finishes without them', async () => {
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        calls.push(url.replace(/^.*\/api/, ''))
        if (url.endsWith('/ocr/batches')) return json(201, { batch_id: 'b2' })
        if (url.endsWith('/uploads-finished')) return json(200, { batch_id: 'b2' })
        return json(422, { error: { code: 'pdf_password_required', message: 'Password.' } })
      }),
    )
    const batchId = await startBatchUpload(
      [{ id: 'f1', file: pdf, pages: 1, counting: false, problem: null }],
      { goal: 'text_only' },
    )
    await vi.waitFor(() => expect(getUploads(batchId)?.awaitingPasswords).toBe(true))
    await skipLockedFiles(batchId)
    expect(getUploads(batchId)?.awaitingPasswords).toBe(false)
    expect(canRetryWithPassword(batchId, getUploads(batchId)!.items[0])).toBe(false)
    expect(calls.at(-1)).toBe('/ocr/batches/b2/uploads-finished')
  })
})
