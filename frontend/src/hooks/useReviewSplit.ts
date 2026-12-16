import { useCallback, useState } from 'react'
import { clampSplit, parseSplit, SPLIT_DEFAULT } from '../utils/split'

/** localStorage key for the review split (a number, in %); no document or personal data. */
export const SPLIT_STORAGE_KEY = 'ocr-platform.review-split'

function readSplit(): number {
  try {
    return parseSplit(window.localStorage.getItem(SPLIT_STORAGE_KEY))
  } catch {
    return SPLIT_DEFAULT // storage disabled: the split still works, it is just not remembered
  }
}

function saveSplit(percent: number) {
  try {
    window.localStorage.setItem(SPLIT_STORAGE_KEY, String(percent))
  } catch {
    // not remembered, but the split still works
  }
}

/** The document panel's share of the review page width, remembered in this browser. */
export function useReviewSplit(): [number, (percent: number, remember?: boolean) => void] {
  const [split, setSplit] = useState(readSplit)
  const change = useCallback((percent: number, remember = true) => {
    const next = clampSplit(percent)
    setSplit(next)
    if (remember) saveSplit(next)
  }, [])
  return [split, change]
}
