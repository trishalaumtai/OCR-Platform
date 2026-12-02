/**
 * Bounding-box helpers for the review overlay.
 *
 * The OCR service gives every element a box as 0..1 fractions of the page image, origin top-left
 * (CONTRACT.md §3). Turning those fractions into CSS percentages means the boxes scale with the
 * preview automatically at any zoom level, with no pixel maths in components.
 */
import type { BBox } from '../types/ocr'

/** How far outside 0..1 a coordinate may be before the box is considered broken (rounding noise). */
const TOLERANCE = 0.02
/** Boxes smaller than this (as a fraction of the page) would be invisible slivers. */
const MIN_SIZE = 0.002

/**
 * A box that can be drawn: every coordinate is a finite number, near the 0..1 range, and min < max.
 * Returns the box clamped to 0..1, or null when it cannot be drawn sensibly.
 */
export function usableBBox(bbox: BBox | null | undefined): BBox | null {
  if (!bbox) return null
  const values = [bbox.xmin, bbox.ymin, bbox.xmax, bbox.ymax]
  if (!values.every((v) => typeof v === 'number' && Number.isFinite(v))) return null
  if (values.some((v) => v < -TOLERANCE || v > 1 + TOLERANCE)) return null

  const clamp = (v: number) => Math.min(Math.max(v, 0), 1)
  const box = {
    xmin: clamp(bbox.xmin),
    ymin: clamp(bbox.ymin),
    xmax: clamp(bbox.xmax),
    ymax: clamp(bbox.ymax),
  }
  if (box.xmax - box.xmin < MIN_SIZE || box.ymax - box.ymin < MIN_SIZE) return null
  return box
}

/** CSS position for a usable box inside a page-sized, position:relative container. */
export function bboxToPercentStyle(box: BBox): {
  left: string
  top: string
  width: string
  height: string
} {
  const pct = (v: number) => `${+(v * 100).toFixed(3)}%`
  return {
    left: pct(box.xmin),
    top: pct(box.ymin),
    width: pct(box.xmax - box.xmin),
    height: pct(box.ymax - box.ymin),
  }
}
