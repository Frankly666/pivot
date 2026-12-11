// @ts-nocheck
/* Verbatim port of /workspace/multica/packages/views/issues/hooks/use-jump-to-latest.ts
 * (JUMP_FOLLOW_MS=2000, isAway threshold, RETURN_WITHIN_SCREENS=0.5, jump's
 * rAF re-pin + user-takeover listeners). The SA-44 feed had an inline
 * approximation that pinned scrollTop once and never followed late content. */
import { useCallback, useEffect, useRef, useState } from 'react'
export const JUMP_FOLLOW_MS = 2000
const RETURN_WITHIN_SCREENS = 0.5
const SHOW_WITHIN_TOP_RATIO = 0.2
const HIDDEN = { away: false, visible: false }

function distanceFromBottom(el: HTMLElement) { return el.scrollHeight - el.scrollTop - el.clientHeight }
function isAway(el: HTMLElement, wasAway: boolean) {
  const threshold = wasAway ? el.clientHeight * RETURN_WITHIN_SCREENS : el.clientHeight
  return distanceFromBottom(el) > threshold
}
function isNearTop(el: HTMLElement) { return el.scrollTop <= el.scrollHeight * SHOW_WITHIN_TOP_RATIO }

export function useJumpToLatest(scrollContainerEl: HTMLElement | null, { nearTopOnly = false, tailPending = false }: { nearTopOnly?: boolean; tailPending?: boolean } = {}) {
  const [state, setState] = useState(HIDDEN)
  const awayRef = useRef(false)
  const cancelJumpRef = useRef<(() => void) | null>(null)
  useEffect(() => {
    if (!scrollContainerEl) { awayRef.current = false; setState(HIDDEN); return }
    let frame = 0
    const measure = () => {
      frame = 0
      const away = tailPending || isAway(scrollContainerEl, awayRef.current)
      awayRef.current = away
      const visible = away && (!nearTopOnly || isNearTop(scrollContainerEl))
      setState((prev) => (prev.away === away && prev.visible === visible ? prev : { away, visible }))
    }
    const schedule = () => { if (frame === 0) frame = requestAnimationFrame(measure) }
    measure()
    scrollContainerEl.addEventListener('scroll', schedule, { passive: true })
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule)
    observer?.observe(scrollContainerEl)
    for (const child of Array.from(scrollContainerEl.children)) observer?.observe(child)
    return () => {
      scrollContainerEl.removeEventListener('scroll', schedule)
      observer?.disconnect()
      if (frame !== 0) cancelAnimationFrame(frame)
    }
  }, [scrollContainerEl, nearTopOnly, tailPending])
  useEffect(() => () => cancelJumpRef.current?.(), [])
  const jump = useCallback(() => {
    const el = scrollContainerEl
    if (!el) return
    cancelJumpRef.current?.()
    const deadline = performance.now() + JUMP_FOLLOW_MS
    let frame = 0
    let cancelled = false
    const toBottom = () => { el.scrollTop = el.scrollHeight - el.clientHeight }
    const tick = () => {
      if (cancelled) return
      if (!el.isConnected || performance.now() >= deadline) { stop(); return }
      if (distanceFromBottom(el) > 1) toBottom()
      frame = requestAnimationFrame(tick)
    }
    const userInputs = ['wheel', 'touchstart', 'pointerdown'] as const
    const doc = el.ownerDocument
    const stop = () => {
      cancelled = true
      cancelAnimationFrame(frame)
      for (const type of userInputs) el.removeEventListener(type, stop)
      doc.removeEventListener('keydown', stop, true)
      if (cancelJumpRef.current === stop) cancelJumpRef.current = null
    }
    for (const type of userInputs) el.addEventListener(type, stop, { passive: true })
    doc.addEventListener('keydown', stop, { capture: true, passive: true })
    cancelJumpRef.current = stop
    toBottom()
    frame = requestAnimationFrame(tick)
  }, [scrollContainerEl])
  return { visible: state.visible, away: state.away, jump }
}
