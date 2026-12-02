import { describe, expect, it } from 'vitest'
import { SAMPLE } from '../test/fixtures'
import { applyEdits, elementAtKey, elementKey, isEditable, listEdits } from './edits'

describe('edits', () => {
  it('keys elements by page number and position', () => {
    expect(elementKey(1, 0)).toBe('1:0')
    expect(elementAtKey(SAMPLE, '1:0')?.text).toBe('Check stock')
    expect(elementAtKey(SAMPLE, '5:0')).toBeNull()
    expect(elementAtKey(SAMPLE, '0:99')).toBeNull()
  })

  it('applies corrections to a copy and never changes the original result', () => {
    const before = JSON.stringify(SAMPLE)
    const reviewed = applyEdits(SAMPLE, { '0:1': 'Ordered for the autumn term.' })
    expect(reviewed.pages[0].elements[1].text).toBe('Ordered for the autumn term.')
    expect(SAMPLE.pages[0].elements[1].text).toBe('Ordered for the spring term.')
    expect(JSON.stringify(SAMPLE)).toBe(before)
    // Untouched pages are shared, not copied.
    expect(reviewed.pages[1]).toBe(SAMPLE.pages[1])
  })

  it('returns the same result when there are no corrections', () => {
    expect(applyEdits(SAMPLE, {})).toBe(SAMPLE)
  })

  it('lists corrections with their original text in reading order', () => {
    expect(
      listEdits(SAMPLE, { '1:0': 'Check stock levels', '0:0': 'Supply Order', '9:9': 'x' }),
    ).toEqual([
      {
        page: 1,
        element_index: 0,
        type: 'Title',
        original: 'Supplies Order',
        edited: 'Supply Order',
      },
      {
        page: 2,
        element_index: 0,
        type: 'Text',
        original: 'Check stock',
        edited: 'Check stock levels',
      },
    ])
  })

  it('lets text, tables and formulas be corrected but not pictures', () => {
    const [title, text, table, picture] = SAMPLE.pages[0].elements
    expect([title, text, table].every(isEditable)).toBe(true)
    expect(isEditable(picture)).toBe(false)
  })
})
