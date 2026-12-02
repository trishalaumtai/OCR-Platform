/**
 * Makes simple LaTeX formulas readable without a math library.
 *
 * The OCR service returns formulas as LaTeX (e.g. `\(x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}\)`).
 * Rendering full LaTeX needs a library such as KaTeX (planned with export in Week 2). Until then
 * this converts the common pieces to Unicode so a person can read the formula:
 *
 *   x = (−b ± √(b² − 4ac)) / (2a)
 *
 * It never guesses: anything it does not recognise is left as written, and the original LaTeX is
 * always available next to it. The output is plain text, rendered by React (so it is escaped).
 */
import { stripFormulaDelimiters } from './latexTable'

const SYMBOLS: Record<string, string> = {
  pm: '±',
  mp: '∓',
  times: '×',
  cdot: '·',
  div: '÷',
  leq: '≤',
  le: '≤',
  geq: '≥',
  ge: '≥',
  neq: '≠',
  ne: '≠',
  approx: '≈',
  equiv: '≡',
  infty: '∞',
  sum: '∑',
  prod: '∏',
  int: '∫',
  partial: '∂',
  to: '→',
  rightarrow: '→',
  leftarrow: '←',
  Rightarrow: '⇒',
  in: '∈',
  alpha: 'α',
  beta: 'β',
  gamma: 'γ',
  delta: 'δ',
  Delta: 'Δ',
  epsilon: 'ε',
  theta: 'θ',
  lambda: 'λ',
  mu: 'μ',
  pi: 'π',
  sigma: 'σ',
  Sigma: 'Σ',
  phi: 'φ',
  omega: 'ω',
  Omega: 'Ω',
  degree: '°',
  circ: '°',
}

const SUPERSCRIPTS: Record<string, string> = {
  '0': '⁰',
  '1': '¹',
  '2': '²',
  '3': '³',
  '4': '⁴',
  '5': '⁵',
  '6': '⁶',
  '7': '⁷',
  '8': '⁸',
  '9': '⁹',
  '+': '⁺',
  '-': '⁻',
  '=': '⁼',
  i: 'ⁱ',
  n: 'ⁿ',
}

const SUBSCRIPTS: Record<string, string> = {
  '0': '₀',
  '1': '₁',
  '2': '₂',
  '3': '₃',
  '4': '₄',
  '5': '₅',
  '6': '₆',
  '7': '₇',
  '8': '₈',
  '9': '₉',
  '+': '₊',
  '-': '₋',
  '=': '₌',
  a: 'ₐ',
  e: 'ₑ',
  i: 'ᵢ',
  j: 'ⱼ',
  k: 'ₖ',
  m: 'ₘ',
  n: 'ₙ',
  o: 'ₒ',
  t: 'ₜ',
  x: 'ₓ',
}

/** `{...}` group starting at `start` (which must be '{'), honouring nesting. */
function readGroup(s: string, start: number): { content: string; end: number } | null {
  if (s[start] !== '{') return null
  let depth = 0
  for (let i = start; i < s.length; i++) {
    if (s[i] === '{') depth++
    else if (s[i] === '}' && --depth === 0) return { content: s.slice(start + 1, i), end: i + 1 }
  }
  return null
}

/** Wraps in brackets unless the text is a single number or letter, so a/b stays unambiguous. */
function bracket(text: string): string {
  return /^(\d+(\.\d+)?|[a-zA-Z])$/.test(text) ? text : `(${text})`
}

function script(text: string, map: Record<string, string>, fallback: string): string {
  const chars = [...text]
  return chars.every((c) => map[c])
    ? chars.map((c) => map[c]).join('')
    : `${fallback}${bracket(text)}`
}

function convert(s: string): string {
  let out = ''
  let i = 0
  while (i < s.length) {
    const ch = s[i]
    if (ch === '\\') {
      const name = s.slice(i + 1).match(/^[a-zA-Z]+/)?.[0]
      if (!name) {
        // Escaped character or spacing command (\, \; \! \{ ...).
        const next = s[i + 1] ?? ''
        out += /[{}%$&#_]/.test(next) ? next : next === ',' || next === ';' ? ' ' : ''
        i += 2
        continue
      }
      const after = i + 1 + name.length
      if (name === 'frac' || name === 'dfrac' || name === 'tfrac') {
        const num = readGroup(s, after)
        const den = num && readGroup(s, num.end)
        if (num && den) {
          out += `${bracket(convert(num.content))} / ${bracket(convert(den.content))}`
          i = den.end
          continue
        }
      }
      if (name === 'sqrt') {
        const arg = readGroup(s, after)
        if (arg) {
          out += `√${bracket(convert(arg.content))}`
          i = arg.end
          continue
        }
      }
      if (name === 'text' || name === 'mathrm' || name === 'mathbf' || name === 'operatorname') {
        const arg = readGroup(s, after)
        if (arg) {
          out += convert(arg.content)
          i = arg.end
          continue
        }
      }
      if (name === 'left' || name === 'right') {
        i = after // \left( and \right) become plain brackets
        continue
      }
      if (name === 'quad' || name === 'qquad') {
        out += '  '
        i = after
        continue
      }
      // A known symbol, or a function name such as \sin: keep the word, drop the backslash.
      const known =
        SYMBOLS[name] ?? (/^(sin|cos|tan|log|ln|exp|lim|max|min)$/.test(name) ? name : null)
      if (known !== null) {
        out += known
        i = after
        continue
      }
      // Unknown command: leave it exactly as written, including its {argument}.
      const arg = readGroup(s, after)
      out += arg ? `\\${name}{${convert(arg.content)}}` : `\\${name}`
      i = arg ? arg.end : after
      continue
    }
    if (ch === '^' || ch === '_') {
      const map = ch === '^' ? SUPERSCRIPTS : SUBSCRIPTS
      const group = readGroup(s, i + 1)
      const raw = group ? group.content : (s[i + 1] ?? '')
      out += script(convert(raw), map, ch)
      i = group ? group.end : i + 2
      continue
    }
    if (ch === '{' || ch === '}') {
      i++ // grouping braces with no meaning on their own
      continue
    }
    out += ch
    i++
  }
  return out
}

/** Readable Unicode version of a LaTeX formula (see the module comment). */
export function formulaToReadable(latex: string): string {
  const text = convert(stripFormulaDelimiters(latex))
  return (
    text
      // Binary minus (after a number, letter, superscript or closing bracket) gets spaces;
      // any other minus is a sign and hugs its number. Both use the real minus sign.
      .replace(/([\w⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ)])\s*-\s*/g, '$1 − ')
      .replace(/-/g, '−')
      .replace(/\s*([=±∓×÷≤≥≠≈<>+])\s*/g, ' $1 ') // breathing room around operators
      .replace(/([(])\s+/g, '$1')
      .replace(/\s+([)])/g, '$1')
      .replace(/\s{2,}/g, ' ')
      .trim()
  )
}
