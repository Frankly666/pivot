export type FloatingPlacement =
  | 'bottom-start'
  | 'bottom-end'
  | 'top-start'
  | 'top-end'
  | 'right-start'
  | 'left-start'

export interface RectLike {
  readonly left: number
  readonly top: number
  readonly right: number
  readonly bottom: number
  readonly width: number
  readonly height: number
}

export interface FloatingOptions {
  readonly trigger: RectLike
  readonly floating: { readonly width: number; readonly height: number }
  readonly viewport: { readonly width: number; readonly height: number }
  readonly placement?: FloatingPlacement
  /** Viewport edge inset (Ep 026: 16px). */
  readonly inset?: number
  /** Gap between trigger and floating panel (Ep 026: 8px). */
  readonly gap?: number
  /** Optional sticky header bottom edge to stay below. */
  readonly topObstacle?: number
  /** Optional fixed bottom bar / toast top edge to stay above. */
  readonly bottomObstacle?: number
}

export interface FloatingPosition {
  readonly left: number
  readonly top: number
  readonly maxHeight: number
  readonly placement: FloatingPlacement
  readonly flipped: boolean
  readonly originX: 'left' | 'right' | 'center'
  readonly originY: 'top' | 'bottom'
}

/**
 * Episode 026 · Floating layer collision avoidance.
 * Order: Flip → Shift → Constrain + internal scroll.
 */
export function computeFloatingPosition(opts: FloatingOptions): FloatingPosition {
  const finite = (value: number, fallback: number) => Number.isFinite(value) ? value : fallback
  const nonNegative = (value: number, fallback: number) => Math.max(0, finite(value, fallback))
  const inset = nonNegative(opts.inset ?? 16, 16)
  const gap = nonNegative(opts.gap ?? 8, 8)
  const preferred = opts.placement ?? 'bottom-start'
  const viewportWidth = nonNegative(opts.viewport.width, 0)
  const viewportHeight = nonNegative(opts.viewport.height, 0)
  const minLeft = inset
  const maxRight = Math.max(inset, viewportWidth - inset)
  const minTop = Math.max(inset, finite(opts.topObstacle ?? 0, 0))
  const maxBottom = Math.min(viewportHeight - inset, finite(opts.bottomObstacle ?? viewportHeight, viewportHeight))
  const safeHeight = Math.max(80, maxBottom - minTop)

  const trigger = {
    left: finite(opts.trigger.left, 0), top: finite(opts.trigger.top, 0),
    right: finite(opts.trigger.right, 0), bottom: finite(opts.trigger.bottom, 0),
  }
  const floating = {
    width: Math.max(0, finite(opts.floating.width, 0)),
    height: Math.max(0, finite(opts.floating.height, 0)),
  }
  let placement: FloatingPlacement = preferred
  let flipped = false

  const isHorizontal = preferred === 'right-start' || preferred === 'left-start'

  if (isHorizontal) {
    const spaceRight = maxRight - (trigger.right + gap)
    const spaceLeft = (trigger.left - gap) - minLeft
    if (preferred === 'right-start' && spaceRight < floating.width && spaceLeft > spaceRight) {
      placement = 'left-start'
      flipped = true
    } else if (preferred === 'left-start' && spaceLeft < floating.width && spaceRight > spaceLeft) {
      placement = 'right-start'
      flipped = true
    }
    const rawLeft = placement === 'right-start'
      ? trigger.right + gap
      : trigger.left - gap - floating.width
    const left = Math.round(Math.max(minLeft, Math.min(rawLeft, maxRight - floating.width)))
    const maxHeight = Math.max(80, Math.min(floating.height, safeHeight))
    const top = Math.round(Math.max(minTop, Math.min(trigger.top, maxBottom - maxHeight)))
    return {
      left,
      top,
      maxHeight,
      placement,
      flipped,
      originX: placement === 'right-start' ? 'left' : 'right',
      originY: 'top',
    }
  }

  const wantsBottom = preferred.startsWith('bottom')
  const spaceBelow = maxBottom - (trigger.bottom + gap)
  const spaceAbove = (trigger.top - gap) - minTop
  if (wantsBottom && spaceBelow < floating.width * 0 + floating.height && spaceAbove > spaceBelow) {
    placement = preferred === 'bottom-end' ? 'top-end' : 'top-start'
    flipped = true
  } else if (!wantsBottom && spaceAbove < floating.height && spaceBelow > spaceAbove) {
    placement = preferred === 'top-end' ? 'bottom-end' : 'bottom-start'
    flipped = true
  }

  const alignEnd = placement.endsWith('-end')
  const rawLeft = alignEnd ? trigger.right - floating.width : trigger.left
  const left = Math.round(Math.max(minLeft, Math.min(rawLeft, maxRight - floating.width)))

  const openingDown = placement.startsWith('bottom')
  const available = openingDown ? spaceBelow : spaceAbove
  const maxHeight = Math.max(80, Math.min(floating.height, Math.max(Math.min(available, safeHeight), safeHeight * 0.45)))
  const effectiveHeight = Math.min(floating.height, maxHeight)
  const rawTop = openingDown ? trigger.bottom + gap : trigger.top - gap - effectiveHeight
  const top = Math.round(Math.max(minTop, Math.min(rawTop, maxBottom - effectiveHeight)))

  return {
    left,
    top,
    maxHeight: Math.round(maxHeight),
    placement,
    flipped,
    originX: alignEnd ? 'right' : 'left',
    originY: openingDown ? 'top' : 'bottom',
  }
}

/**
 * Episode 026 · Cursor-following bubble flip hysteresis (24px dead zone so it
 * never jitters back and forth near the viewport edge).
 */
export function shouldFlipCursorBubble(
  cursorX: number,
  bubbleWidth: number,
  viewportWidth: number,
  currentlyLeft: boolean,
  inset = 16,
  gap = 12,
  hysteresis = 24,
): boolean {
  const rightEdgeNeeded = cursorX + gap + bubbleWidth + inset
  if (currentlyLeft) {
    return rightEdgeNeeded + hysteresis > viewportWidth
  }
  return rightEdgeNeeded > viewportWidth
}

/**
 * Episode 026 · Dismiss an open menu immediately when the user scrolls outside it
 * (or when its trigger scrolls behind a sticky header / out of the viewport).
 */
export function listenOutsideScrollDismiss(
  panel: HTMLElement | null,
  onDismiss: () => void,
  trigger?: HTMLElement | null,
  stickyTopOffset = 0,
): () => void {
  const onScroll = (event: Event) => {
    const target = event.target
    if (panel && target instanceof Node && panel.contains(target)) return
    if (trigger && trigger.isConnected) {
      const rect = trigger.getBoundingClientRect()
      if (rect.bottom < stickyTopOffset || rect.top > window.innerHeight) {
        onDismiss()
        return
      }
    }
    onDismiss()
  }
  window.addEventListener('scroll', onScroll, { capture: true, passive: true })
  return () => window.removeEventListener('scroll', onScroll, { capture: true })
}
