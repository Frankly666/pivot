import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Episode 017 · Anti-flicker loading threshold:
 * - Never shows standalone loading indicator under `delayMs` (default 300ms).
 * - Once visible, holds for at least `minHoldMs` (default 500ms) so the UI never flickers.
 */
export function useDelayedLoading(active: boolean, delayMs = 300, minHoldMs = 500): boolean {
  const [visible, setVisible] = useState(false)
  const shownAt = useRef<number | null>(null)

  useEffect(() => {
    let timer = 0
    if (active) {
      if (visible) return
      timer = window.setTimeout(() => {
        shownAt.current = Date.now()
        setVisible(true)
      }, delayMs)
    } else if (visible) {
      const elapsed = shownAt.current ? Date.now() - shownAt.current : minHoldMs
      const remaining = Math.max(0, minHoldMs - elapsed)
      timer = window.setTimeout(() => {
        shownAt.current = null
        setVisible(false)
      }, remaining)
    }
    return () => {
      if (timer) window.clearTimeout(timer)
    }
  }, [active, delayMs, minHoldMs, visible])

  return visible
}

/**
 * Episode 017 · Full-turn refresh spinner:
 * Starts rotating immediately on press, guarantees at least one full 360deg rotation
 * (640ms), and stops cleanly at an integer multiple of 360deg.
 */
export function useFullTurnSpin(loading: boolean, turnMs = 640) {
  const [spinning, setSpinning] = useState(false)
  const startedAt = useRef<number | null>(null)

  const trigger = useCallback(() => {
    startedAt.current = Date.now()
    setSpinning(true)
  }, [])

  useEffect(() => {
    if (loading) {
      if (startedAt.current === null) startedAt.current = Date.now()
      setSpinning(true)
      return
    }
    if (!spinning || startedAt.current === null) return
    const elapsed = Math.max(1, Date.now() - startedAt.current)
    const turns = Math.max(1, Math.ceil(elapsed / turnMs))
    const remaining = Math.max(0, turns * turnMs - elapsed)
    const timer = window.setTimeout(() => {
      startedAt.current = null
      setSpinning(false)
    }, remaining)
    return () => window.clearTimeout(timer)
  }, [loading, spinning, turnMs])

  return { spinning, trigger } as const
}

/** Episode 017 · Optimistic update failure 6px subtle horizontal shake on the row/card. */
export function triggerOptimisticShake(el: HTMLElement | null) {
  if (!el) return
  delete el.dataset.optimisticError
  void el.offsetWidth
  el.dataset.optimisticError = 'true'
  window.setTimeout(() => {
    if (el.dataset.optimisticError === 'true') delete el.dataset.optimisticError
  }, 360)
}

export interface Point2D {
  readonly x: number
  readonly y: number
}

function cross(a: Point2D, b: Point2D, c: Point2D) {
  return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)
}

/**
 * Episode 002 · Amazon Safe-Triangle geometry for cascading / hover submenus:
 * Returns true when `curr` lies inside the triangle formed by `prev` and the near edge
 * corners of the submenu rectangle, preventing diagonal mouse movement from flickering rows.
 */
export function isPointInSafeTriangle(
  curr: Point2D,
  prev: Point2D,
  submenuRect: Pick<DOMRect, 'left' | 'right' | 'top' | 'bottom'>,
  submenuSide: 'right' | 'left' = 'right',
): boolean {
  const edgeX = submenuSide === 'right' ? submenuRect.left : submenuRect.right
  const topCorner: Point2D = { x: edgeX, y: submenuRect.top }
  const bottomCorner: Point2D = { x: edgeX, y: submenuRect.bottom }
  const d1 = cross(curr, prev, topCorner)
  const d2 = cross(curr, topCorner, bottomCorner)
  const d3 = cross(curr, bottomCorner, prev)
  const hasNeg = d1 < 0 || d2 < 0 || d3 < 0
  const hasPos = d1 > 0 || d2 > 0 || d3 > 0
  return !(hasNeg && hasPos)
}

/** Episode 002 · Hover submenu timing constants (220ms open, 360ms close, 1200ms safe-zone max hold). */
export const SAFE_MENU_TIMING = {
  openDelayMs: 220,
  closeDelayMs: 360,
  maxHoldMs: 1200,
} as const
