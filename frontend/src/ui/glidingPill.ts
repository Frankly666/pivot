/**
 * Episode 015 · True "Stretch-then-Settle" Gliding Pill choreographer.
 * The pill keeps its native rounded rectangle while its width or height travels
 * through a real bridge envelope. This avoids the ovalised corners caused by
 * transform scaling and lets the leading edge arrive before the tail settles.
 */
export interface PillRect {
  readonly x: number
  readonly y: number
  readonly w: number
  readonly h: number
}

export function animatePillStretch(
  el: HTMLElement | null,
  from: PillRect,
  to: PillRect,
  horizontal = true,
): void {
  if (!el || typeof el.animate !== 'function') return
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    || document.documentElement.dataset.reducedMotion === 'true'
  if (reduced) return

  const start = horizontal ? from.x : from.y
  const end = horizontal ? to.x : to.y
  if (Math.abs(end - start) < 4) return

  const sizeProperty = horizontal ? 'width' : 'height'
  const initialSize = horizontal ? from.w : from.h
  const targetSize = horizontal ? to.w : to.h
  // Move the leading edge first and let the trailing edge catch up. Keeping
  // the two edges independent preserves the pill's native corner radius.
  const movingRight = horizontal ? to.x > from.x : to.y > from.y
  const maxRefSize = Math.max(initialSize, targetSize)
  const isLongJump = Math.abs(end - start) > maxRefSize * 2.3
  const leadingFraction = movingRight ? 0.18 : 0.92
  const trailingFraction = movingRight ? 0.92 : 0.18
  const fromFarEdge = start + initialSize
  const toFarEdge = end + targetSize
  let midLeft = start + (end - start) * leadingFraction
  let midWidth = fromFarEdge + (toFarEdge - fromFarEdge) * trailingFraction - midLeft
  if (isLongJump) {
    midWidth = Math.min(midWidth, maxRefSize * 2.8)
    const midCenter = (start + initialSize / 2 + end + targetSize / 2) / 2
    midLeft = midCenter - midWidth / 2
  }
  const midX = horizontal ? midLeft : from.x + (to.x - from.x) * 0.38
  const midY = horizontal ? from.y + (to.y - from.y) * 0.38 : midLeft
  const current = el.getAnimations?.().find(a => a.id === 'glide')
  const live = current ? getComputedStyle(el) : null
  const startTransform = live?.transform
  const startSize = live?.[sizeProperty]
  const roundedClip = 'inset(0 round 999px)'

  current?.cancel()
  el.animate(
    [
      {
        transform: startTransform ?? `translate3d(${from.x}px, ${from.y}px, 0)`,
        [sizeProperty]: startSize ?? `${initialSize}px`,
        clipPath: roundedClip,
        offset: 0,
        easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
      },
      {
        transform: `translate3d(${midX}px, ${midY}px, 0)`,
        [sizeProperty]: `${midWidth}px`,
        clipPath: roundedClip,
        offset: 0.38,
        easing: 'cubic-bezier(0.32, 0.72, 0, 1)',
      },
      {
        transform: `translate3d(${to.x}px, ${to.y}px, 0)`,
        [sizeProperty]: `${targetSize}px`,
        clipPath: roundedClip,
        offset: 1,
      },
    ],
    { id: 'glide', duration: isLongJump ? 300 : 242, easing: 'linear' },
  )
}
