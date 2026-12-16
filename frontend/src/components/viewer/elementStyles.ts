/**
 * One look per OCR element type, shared by the bounding-box overlay and the result list so a box
 * and its text block are visibly the same thing. Labels are plain language for clients and are
 * translated: `elementLabelKey(type)` gives the translation key.
 *
 * Each type has its own clear colour with a light fill; a selected box keeps its type's colour,
 * a little stronger, so the page underneath stays readable.
 */
import type { ElementType } from '../../types/ocr'

export function elementLabelKey(type: string): string {
  return `elements.types.${type in ELEMENT_STYLES ? type : 'Text'}`
}

interface ElementStyle {
  /** Box outline and tint on the preview. */
  box: string
  /** Stronger version for the selected box. */
  boxSelected: string
  /** Left accent bar of the matching block in the result list. */
  accent: string
  /** Small legend swatch. */
  swatch: string
}

export const ELEMENT_STYLES: Record<ElementType, ElementStyle> = {
  Title: {
    box: 'border-amber bg-amber/10',
    boxSelected: 'border-gold bg-amber/30 ring-amber/50',
    accent: 'bg-amber',
    swatch: 'bg-amber',
  },
  'Section-header': {
    box: 'border-amber bg-amber/10',
    boxSelected: 'border-gold bg-amber/30 ring-amber/50',
    accent: 'bg-amber',
    swatch: 'bg-amber',
  },
  Text: {
    box: 'border-sky-500 bg-sky-400/10',
    boxSelected: 'border-sky-600 bg-sky-400/30 ring-sky-500/50',
    accent: 'bg-sky-500',
    swatch: 'bg-sky-500',
  },
  Caption: {
    box: 'border-stone-500 bg-stone-400/10',
    boxSelected: 'border-stone-600 bg-stone-400/30 ring-stone-500/50',
    accent: 'bg-stone-500',
    swatch: 'bg-stone-500',
  },
  Table: {
    box: 'border-emerald-500 bg-emerald-400/10',
    boxSelected: 'border-emerald-600 bg-emerald-400/30 ring-emerald-500/50',
    accent: 'bg-emerald-500',
    swatch: 'bg-emerald-500',
  },
  Picture: {
    box: 'border-violet-500 bg-violet-400/10',
    boxSelected: 'border-violet-600 bg-violet-400/30 ring-violet-500/50',
    accent: 'bg-violet-500',
    swatch: 'bg-violet-500',
  },
  Formula: {
    box: 'border-rose-500 bg-rose-400/10',
    boxSelected: 'border-rose-600 bg-rose-400/30 ring-rose-500/50',
    accent: 'bg-rose-500',
    swatch: 'bg-rose-500',
  },
}

/** Legend entries (translation keys): headings share the title colour, so they are listed once. */
export const LEGEND: { labelKey: string; swatch: string }[] = [
  { labelKey: 'elements.legendTitleHeading', swatch: ELEMENT_STYLES.Title.swatch },
  { labelKey: 'elements.types.Text', swatch: ELEMENT_STYLES.Text.swatch },
  { labelKey: 'elements.types.Table', swatch: ELEMENT_STYLES.Table.swatch },
  { labelKey: 'elements.types.Picture', swatch: ELEMENT_STYLES.Picture.swatch },
  { labelKey: 'elements.types.Formula', swatch: ELEMENT_STYLES.Formula.swatch },
  { labelKey: 'elements.types.Caption', swatch: ELEMENT_STYLES.Caption.swatch },
]
