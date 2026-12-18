/**
 * Picture regions that are noise (user testing finding 3.5): an icon or bullet on a screenshot
 * became its own "Image" block, and one gave "Text in the image: ?". Same rules as the server's
 * exports (is_tiny_picture / has_words in backend/app/services/exports/common.py), so the review
 * page, the export menu's picture count and the exported files agree.
 */
import type { OcrElement } from '../types/ocr'
import { usableBBox } from './bbox'

/** Both sides under this share of the page, and an area under TINY_PICTURE_AREA: an icon. */
export const TINY_PICTURE_SIDE = 0.08
export const TINY_PICTURE_AREA = 0.0025

export function isTinyPicture(element: OcrElement): boolean {
  if (element.type !== 'Picture') return false
  const box = usableBBox(element.bbox)
  if (!box) return false
  const width = box.xmax - box.xmin
  const height = box.ymax - box.ymin
  return (
    width < TINY_PICTURE_SIDE && height < TINY_PICTURE_SIDE && width * height < TINY_PICTURE_AREA
  )
}

/** Text read inside a picture, or '' when it is only symbols ("?", "•"). */
export function pictureText(element: OcrElement): string {
  return /[\p{L}\p{N}]/u.test(element.text) ? element.text : ''
}
