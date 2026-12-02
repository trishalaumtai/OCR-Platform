import { describe, expect, it } from 'vitest'
import { formulaToReadable } from './formula'

describe('formulaToReadable', () => {
  it.each([
    // The two formulas in the mock "formula" fixture.
    [String.raw`\(x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}\)`, 'x = (−b ± √(b² − 4ac)) / (2a)'],
    [String.raw`\(b^2-4ac=(-4)^2-4(2)(-6)=64\)`, 'b² − 4ac = (−4)² − 4(2)(−6) = 64'],
    [String.raw`\[E = mc^2\]`, 'E = mc²'],
    [String.raw`\(\frac{1}{2}\)`, '1 / 2'],
    [String.raw`\(\sum_{i=1}^{n} x_i \leq \alpha\)`, '∑ᵢ₌₁ⁿ xᵢ ≤ α'],
    [String.raw`\(y = -x + 3\)`, 'y = −x + 3'],
  ])('%s', (latex, readable) => {
    expect(formulaToReadable(latex)).toBe(readable)
  })

  it('leaves commands it does not know exactly as written', () => {
    expect(formulaToReadable(String.raw`\(\unknown{x} + 1\)`)).toBe(String.raw`\unknown{x} + 1`)
  })

  it('keeps markup-like text as plain text (React escapes it when rendering)', () => {
    expect(formulaToReadable('<b>1</b>')).toBe('< b > 1 < /b >')
  })

  it('handles an empty formula', () => {
    expect(formulaToReadable('')).toBe('')
  })
})
