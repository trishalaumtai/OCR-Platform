import { describe, expect, it } from 'vitest'
import { batchPart } from './batchPart'

describe('batchPart', () => {
  it('numbers the parts of a split selection', () => {
    expect(batchPart({ part_number: 1, part_count: 3 })).toEqual({ number: 1, count: 3 })
    expect(batchPart({ part_number: 12, part_count: 12 })).toEqual({ number: 12, count: 12 })
  })

  it('is null for a batch that was not split', () => {
    expect(batchPart({})).toBeNull()
    expect(batchPart({ part_number: null, part_count: null })).toBeNull()
  })
})
