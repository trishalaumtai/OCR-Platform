/** The review page's document/result split: the document panel's share of the width, in %. */
export const SPLIT_MIN = 30
export const SPLIT_MAX = 70
export const SPLIT_DEFAULT = 50

export function clampSplit(percent: number): number {
  if (!Number.isFinite(percent)) return SPLIT_DEFAULT
  return Math.min(Math.max(Math.round(percent), SPLIT_MIN), SPLIT_MAX)
}

/** The split for a pointer at `x` over a container spanning `left`..`left + width`. */
export function splitAt(x: number, left: number, width: number): number {
  if (width <= 0) return SPLIT_DEFAULT
  return clampSplit(((x - left) / width) * 100)
}

/** A saved split (from storage), or the default when there is none or it is not a number. */
export function parseSplit(saved: string | null): number {
  if (saved === null || saved.trim() === '') return SPLIT_DEFAULT
  return clampSplit(Number(saved))
}
