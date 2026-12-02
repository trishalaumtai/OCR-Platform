/**
 * One look per OCR element type, shared by the bounding-box overlay and the result list so a box
 * and its text block are visibly the same thing. Labels are plain language for clients.
 */
import type { ElementType } from '../../types/ocr'

interface ElementStyle {
  /** What a client calls it. */
  label: string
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
    label: 'Title',
    box: 'border-brand-500 bg-brand-400/10',
    boxSelected: 'border-brand-600 bg-brand-400/30 ring-brand-500/50',
    accent: 'bg-brand-500',
    swatch: 'bg-brand-500',
  },
  'Section-header': {
    label: 'Heading',
    box: 'border-brand-500 bg-brand-400/10',
    boxSelected: 'border-brand-600 bg-brand-400/30 ring-brand-500/50',
    accent: 'bg-brand-500',
    swatch: 'bg-brand-500',
  },
  Text: {
    label: 'Text',
    box: 'border-sky-500 bg-sky-400/10',
    boxSelected: 'border-sky-600 bg-sky-400/30 ring-sky-500/50',
    accent: 'bg-sky-500',
    swatch: 'bg-sky-500',
  },
  Caption: {
    label: 'Caption',
    box: 'border-stone-500 bg-stone-400/10',
    boxSelected: 'border-stone-600 bg-stone-400/30 ring-stone-500/50',
    accent: 'bg-stone-500',
    swatch: 'bg-stone-500',
  },
  Table: {
    label: 'Table',
    box: 'border-emerald-500 bg-emerald-400/10',
    boxSelected: 'border-emerald-600 bg-emerald-400/30 ring-emerald-500/50',
    accent: 'bg-emerald-500',
    swatch: 'bg-emerald-500',
  },
  Picture: {
    label: 'Image',
    box: 'border-violet-500 bg-violet-400/10',
    boxSelected: 'border-violet-600 bg-violet-400/30 ring-violet-500/50',
    accent: 'bg-violet-500',
    swatch: 'bg-violet-500',
  },
  Formula: {
    label: 'Formula',
    box: 'border-rose-500 bg-rose-400/10',
    boxSelected: 'border-rose-600 bg-rose-400/30 ring-rose-500/50',
    accent: 'bg-rose-500',
    swatch: 'bg-rose-500',
  },
}

/** Legend entries: headings share the title colour, so they are listed once. */
export const LEGEND: { label: string; swatch: string }[] = [
  { label: 'Title / heading', swatch: ELEMENT_STYLES.Title.swatch },
  { label: 'Text', swatch: ELEMENT_STYLES.Text.swatch },
  { label: 'Table', swatch: ELEMENT_STYLES.Table.swatch },
  { label: 'Image', swatch: ELEMENT_STYLES.Picture.swatch },
  { label: 'Formula', swatch: ELEMENT_STYLES.Formula.swatch },
  { label: 'Caption', swatch: ELEMENT_STYLES.Caption.swatch },
]
