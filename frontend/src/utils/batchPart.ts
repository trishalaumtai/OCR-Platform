import type { BatchSummary } from '../types/ocr'

/** A batch that is one part of a split selection: "Batch 1 of 3". Null for a batch that was not split. */
export function batchPart(
  batch: Pick<BatchSummary, 'part_number' | 'part_count'>,
): { number: number; count: number } | null {
  const { part_number: number, part_count: count } = batch
  return number && count ? { number, count } : null
}
