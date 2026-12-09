import { describe, expect, it } from 'vitest'
import { ApiError } from '../services/api'
import type { GoalInfo, ProcessDocumentResponse } from '../types/ocr'
import { responseOf, SAMPLE } from '../test/fixtures'
import { INITIAL_STATE, reducer, toProcessingError, type State } from './sessionReducer'

const fileA = new File(['a'], 'a.pdf')
const fileB = new File(['b'], 'b.png')
const response = { simulated: true } as ProcessDocumentResponse
const goal = { id: 'editable_copy' } as GoalInfo
const error = { code: 'x', message: 'failed', simulated: false, retryable: true }

const run = (...actions: Parameters<typeof reducer>[1][]): State =>
  actions.reduce(reducer, INITIAL_STATE)

describe('session reducer', () => {
  it('follows the happy path: select, process, complete', () => {
    const state = run(
      { type: 'select', file: fileA },
      { type: 'start' },
      { type: 'succeed', response, goal },
    )
    expect(state.status).toBe('completed')
    expect(state.response).toBe(response)
    expect(state.file).toBe(fileA)
  })

  it('clears the previous result when a different file is selected', () => {
    const state = run(
      { type: 'select', file: fileA },
      { type: 'start' },
      { type: 'succeed', response, goal },
      { type: 'select', file: fileB },
    )
    expect(state).toMatchObject({
      file: fileB,
      status: 'ready',
      response: null,
      responseGoal: null,
    })
  })

  it('clears result and error when the file is removed', () => {
    const state = run(
      { type: 'select', file: fileA },
      { type: 'start' },
      { type: 'fail', error },
      { type: 'remove' },
    )
    expect(state).toMatchObject({ file: null, status: 'idle', response: null, error: null })
  })

  it('never keeps a stale result after a failed retry', () => {
    const state = run(
      { type: 'select', file: fileA },
      { type: 'start' },
      { type: 'succeed', response, goal },
      { type: 'start' },
      { type: 'fail', error },
    )
    expect(state).toMatchObject({ status: 'failed', response: null, error })
  })

  it('returns to ready on cancel and keeps settings', () => {
    const state = run(
      { type: 'settings', patch: { goal: 'tables' } },
      { type: 'select', file: fileA },
      { type: 'start' },
      { type: 'cancelled' },
    )
    expect(state.status).toBe('ready')
    expect(state.settings.goal).toBe('tables')
  })

  it('dismissing an error goes back to ready', () => {
    const state = run(
      { type: 'select', file: fileA },
      { type: 'start' },
      { type: 'fail', error },
      { type: 'dismissError' },
    )
    expect(state).toMatchObject({ status: 'ready', error: null })
  })
})

describe('session reducer ignores out-of-order events', () => {
  const processing = run({ type: 'select', file: fileA }, { type: 'start' })

  it('ignores a second start while processing (no duplicate submission)', () => {
    expect(reducer(processing, { type: 'start' })).toBe(processing)
  })

  it('cannot start without a file', () => {
    expect(reducer(INITIAL_STATE, { type: 'start' })).toBe(INITIAL_STATE)
  })

  it('drops a late result that arrives after cancel', () => {
    const cancelled = reducer(processing, { type: 'cancelled' })
    const late = reducer(cancelled, { type: 'succeed', response, goal })
    expect(late).toBe(cancelled)
    expect(late.response).toBeNull()
  })

  it('drops a late result for the previous file after a new file is selected', () => {
    const replaced = reducer(processing, { type: 'select', file: fileB })
    const late = reducer(replaced, { type: 'succeed', response, goal })
    expect(late.file).toBe(fileB)
    expect(late.status).toBe('ready')
    expect(late.response).toBeNull()
  })

  it('ignores a late failure after completion', () => {
    const done = reducer(processing, { type: 'succeed', response, goal })
    expect(reducer(done, { type: 'fail', error })).toBe(done)
  })

  it('locks settings while processing', () => {
    expect(reducer(processing, { type: 'settings', patch: { goal: 'tables' } })).toBe(processing)
  })

  it('can retry after a failure and succeed', () => {
    const state = run(
      { type: 'select', file: fileA },
      { type: 'start' },
      { type: 'fail', error },
      { type: 'start' },
      { type: 'succeed', response, goal },
    )
    expect(state.status).toBe('completed')
    expect(state.error).toBeNull()
  })
})

describe('toProcessingError', () => {
  it.each([
    [new ApiError(0, 'network_error', 'down'), true],
    [new ApiError(0, 'timeout', 'slow'), true],
    [new ApiError(502, 'ocr_service_failed', 'boom', true), true],
    [new ApiError(422, 'file_damaged', 'bad file'), false],
    [new ApiError(413, 'file_too_large', 'big'), false],
  ])('%s → retryable %s', (apiError, retryable) => {
    expect(toProcessingError(apiError)).toMatchObject({
      code: apiError.code,
      message: apiError.message,
      simulated: apiError.simulated,
      retryable,
    })
  })

  it('gives a generic message for unknown errors', () => {
    expect(toProcessingError(new TypeError('x')).message).toBe(
      'Something went wrong while processing the document.',
    )
  })
})

describe('session reducer: corrections', () => {
  const real = responseOf(SAMPLE)
  const completed = run(
    { type: 'select', file: fileA },
    { type: 'start' },
    { type: 'succeed', response: real, goal },
  )

  it('stores a correction without touching the response', () => {
    const state = reducer(completed, { type: 'editElement', key: '0:1', text: 'Fixed' })
    expect(state.edits).toEqual({ '0:1': 'Fixed' })
    expect(state.response?.result.pages[0].elements[1].text).toBe('Ordered for the spring term.')
  })

  it('treats typing the original text back as undoing the correction', () => {
    const edited = reducer(completed, { type: 'editElement', key: '0:1', text: 'Fixed' })
    const back = reducer(edited, {
      type: 'editElement',
      key: '0:1',
      text: 'Ordered for the spring term.',
    })
    expect(back.edits).toEqual({})
  })

  it('ignores unknown elements, pictures, and edits without a result', () => {
    expect(reducer(completed, { type: 'editElement', key: '7:0', text: 'x' })).toBe(completed)
    expect(reducer(completed, { type: 'editElement', key: '0:3', text: 'x' })).toBe(completed)
    expect(reducer(INITIAL_STATE, { type: 'editElement', key: '0:0', text: 'x' })).toBe(
      INITIAL_STATE,
    )
  })

  it('undoes one or all corrections', () => {
    const two = [
      { type: 'editElement', key: '0:0', text: 'A' },
      { type: 'editElement', key: '0:1', text: 'B' },
    ] as const
    const state = two.reduce(reducer, completed)
    expect(reducer(state, { type: 'revertElement', key: '0:0' }).edits).toEqual({ '0:1': 'B' })
    expect(reducer(state, { type: 'revertAllEdits' }).edits).toEqual({})
  })

  it('clears corrections whenever the result changes', () => {
    const edited = reducer(completed, { type: 'editElement', key: '0:0', text: 'A' })
    expect(reducer(edited, { type: 'start' }).edits).toEqual({})
    expect(reducer(edited, { type: 'select', file: fileB }).edits).toEqual({})
    expect(reducer(edited, { type: 'remove' }).edits).toEqual({})
    // Going back to the upload page and returning (settings changes) keeps them.
    expect(reducer(edited, { type: 'settings', patch: { goal: 'tables' } }).edits).toEqual({
      '0:0': 'A',
    })
  })
})

describe('session reducer: background jobs', () => {
  it('tracks the job status only while processing, and clears it afterwards', () => {
    const processing = run({ type: 'select', file: fileA }, { type: 'start' })
    const queued = reducer(processing, { type: 'jobProgress', status: 'queued' })
    expect(queued.jobStatus).toBe('queued')
    expect(reducer(queued, { type: 'jobProgress', status: 'running' }).jobStatus).toBe('running')
    expect(reducer(queued, { type: 'succeed', response, goal }).jobStatus).toBeNull()
    expect(reducer(queued, { type: 'fail', error }).jobStatus).toBeNull()
    expect(reducer(queued, { type: 'cancelled' }).jobStatus).toBeNull()
    const idle = run({ type: 'select', file: fileA })
    expect(reducer(idle, { type: 'jobProgress', status: 'running' })).toBe(idle)
  })
})

describe('session reducer: stored documents', () => {
  const stored = { ...responseOf(SAMPLE), job_id: 'job-9', corrections: { '0:0': 'Saved' } }

  it('opens a stored document with its saved corrections', () => {
    const state = reducer(INITIAL_STATE, { type: 'open', file: fileA, response: stored, goal })
    expect(state).toMatchObject({ status: 'completed', file: fileA, response: stored, error: null })
    expect(state.edits).toEqual({ '0:0': 'Saved' })
  })

  it('does not open over a request in progress', () => {
    const processing = run({ type: 'select', file: fileA }, { type: 'start' })
    expect(reducer(processing, { type: 'open', file: fileB, response: stored, goal })).toBe(
      processing,
    )
  })

  it('forgets the current document when it is deleted, and only that one', () => {
    const open = reducer(INITIAL_STATE, { type: 'open', file: fileA, response: stored, goal })
    expect(reducer(open, { type: 'forget', jobId: 'other' })).toBe(open)
    expect(reducer(open, { type: 'forget', jobId: 'job-9' })).toMatchObject({
      file: null,
      status: 'idle',
      response: null,
      edits: {},
    })
  })
})
