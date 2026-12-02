import { describe, expect, it } from 'vitest'
import { ApiError } from '../services/api'
import type { GoalInfo, ProcessDocumentResponse } from '../types/ocr'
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
