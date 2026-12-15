/**
 * One look per OCR element type, shared by the bounding-box overlay and the result list so a box
 * and its text block are visibly the same thing. Labels are plain language for clients and are
 * translated: `elementLabelKey(type)` gives the translation key.
 *
 * Pastel palette: each type keeps its own distinguishable hue (gold, sky, mint, sage, lilac,
 * rose) as a barely-tinted fill with a firmer ink border, so boxes stay readable over a scanned
 * page without colouring it in. The selected box is always AKAL amber, whatever the type.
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
    box: 'border-gold bg-pastel-sand/15',
    boxSelected: 'border-amber bg-amber-light/60 ring-amber/30',
    accent: 'bg-gold',
    swatch: 'bg-gold',
  },
  'Section-header': {
    box: 'border-gold bg-pastel-sand/15',
    boxSelected: 'border-amber bg-amber-light/60 ring-amber/30',
    accent: 'bg-gold',
    swatch: 'bg-gold',
  },
  Text: {
    box: 'border-sky-ink/45 bg-pastel-sky/15',
    boxSelected: 'border-amber bg-amber-light/60 ring-amber/30',
    accent: 'bg-sky-ink',
    swatch: 'bg-sky-ink',
  },
  Caption: {
    box: 'border-mint-ink/45 bg-pastel-mint/15',
    boxSelected: 'border-amber bg-amber-light/60 ring-amber/30',
    accent: 'bg-mint-ink',
    swatch: 'bg-mint-ink',
  },
  Table: {
    box: 'border-sage-ink/45 bg-pastel-sage/15',
    boxSelected: 'border-amber bg-amber-light/60 ring-amber/30',
    accent: 'bg-sage-ink',
    swatch: 'bg-sage-ink',
  },
  Picture: {
    box: 'border-lilac-ink/45 bg-pastel-lilac/15',
    boxSelected: 'border-amber bg-amber-light/60 ring-amber/30',
    accent: 'bg-lilac-ink',
    swatch: 'bg-lilac-ink',
  },
  Formula: {
    box: 'border-rose-ink/45 bg-pastel-rose/15',
    boxSelected: 'border-amber bg-amber-light/60 ring-amber/30',
    accent: 'bg-rose-ink',
    swatch: 'bg-rose-ink',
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
