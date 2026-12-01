/** Zoom levels relative to "fit": 1 = the whole page fits in the preview area. */
export const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4] as const

export function nextZoom(current: number, direction: 1 | -1): number {
  if (direction === 1) return ZOOM_STEPS.find((step) => step > current + 1e-6) ?? current
  return [...ZOOM_STEPS].reverse().find((step) => step < current - 1e-6) ?? current
}

export const MIN_ZOOM = ZOOM_STEPS[0]
export const MAX_ZOOM = ZOOM_STEPS[ZOOM_STEPS.length - 1]

/**
 * The scale at which a page of `content` size fits entirely inside `available`.
 * `allowUpscale: false` keeps small images at their natural size instead of blowing them up.
 */
export function fitScale(
  content: { width: number; height: number },
  available: { width: number; height: number },
  allowUpscale = true,
): number {
  if (content.width <= 0 || content.height <= 0 || available.width <= 0 || available.height <= 0) {
    return 1
  }
  const scale = Math.min(available.width / content.width, available.height / content.height)
  return allowUpscale ? scale : Math.min(scale, 1)
}
