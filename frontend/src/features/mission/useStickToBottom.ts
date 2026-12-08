/** M1 · stick-to-bottom for the task detail timeline.
 * Two thresholds: <=4px counts as "at bottom" (keeps following), >100px reveals the round
 * back-to-bottom button. Scrolls caused by the hook itself are ignored for 150ms so a
 * programmatic scroll is never mistaken for the user scrolling away.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

export const AT_BOTTOM_THRESHOLD_PX = 100
export const FOLLOW_BOTTOM_THRESHOLD_PX = 4
export const PROGRAMMATIC_SCROLL_GUARD_MS = 150

/** Distance from the bottom of a scroll container. */
export function distanceFromBottom(scrollTop: number, clientHeight: number, scrollHeight: number): number {
  return Math.max(0, scrollHeight - clientHeight - scrollTop)
}

/** The two-threshold decision: keep following / attach the observer / show the button. */
export function bottomState(distance: number): { readonly following: boolean; readonly showButton: boolean } {
  return { following: distance <= FOLLOW_BOTTOM_THRESHOLD_PX, showButton: distance > AT_BOTTOM_THRESHOLD_PX }
}

export interface StickToBottom {
  /** Attach to the scroll container (the modal body). */
  readonly scrollRef: (node: HTMLElement | null) => void
  /** Attach to the growing content (the timeline page). */
  readonly contentRef: (node: HTMLElement | null) => void
  /** >100px from the bottom; the caller renders the round button with AnimatePresence. */
  readonly showButton: boolean
  /** Smooth scroll back to the bottom and resume following. */
  readonly scrollToBottom: () => void
}

export function useStickToBottom(): StickToBottom {
  const scrollEl = useRef<HTMLElement | null>(null)
  const contentEl = useRef<HTMLElement | null>(null)
  const frame = useRef<number | null>(null)
  const guardUntil = useRef(0)
  const following = useRef(true)
  const [showButton, setShowButton] = useState(false)

  const atBottom = useCallback((node: HTMLElement) => {
    guardUntil.current = Date.now() + PROGRAMMATIC_SCROLL_GUARD_MS
    node.scrollTop = Math.max(0, node.scrollHeight - node.clientHeight)
    following.current = true
    setShowButton(false)
  }, [])

  const scrollToBottom = useCallback(() => {
    const node = scrollEl.current
    if (!node) return
    guardUntil.current = Date.now() + PROGRAMMATIC_SCROLL_GUARD_MS
    if (typeof node.scrollTo === 'function') {
      node.scrollTo({ top: Math.max(0, node.scrollHeight - node.clientHeight), behavior: 'smooth' })
    } else {
      atBottom(node)
    }
    following.current = true
    setShowButton(false)
  }, [atBottom])

  /** One rAF per burst of scroll/resize events: never scroll once per streamed line. */
  const scheduleAutoFollow = useCallback(() => {
    if (frame.current !== null) return
    frame.current = requestAnimationFrame(() => {
      frame.current = null
      const node = scrollEl.current
      if (!node) return
      const distance = distanceFromBottom(node.scrollTop, node.clientHeight, node.scrollHeight)
      if (Date.now() < guardUntil.current) {
        // Programmatic smooth scroll emits scroll events; only refresh the button state here.
        setShowButton(!following.current && bottomState(distance).showButton)
        return
      }
      const next = bottomState(distance)
      following.current = following.current ? next.following : false
      setShowButton(next.showButton)
      if (following.current && distance > FOLLOW_BOTTOM_THRESHOLD_PX) atBottom(node)
    })
  }, [atBottom])

  const scrollRef = useCallback((node: HTMLElement | null) => {
    scrollEl.current = node
    if (node) atBottom(node)
  }, [atBottom])

  const contentRef = useCallback((node: HTMLElement | null) => {
    contentEl.current = node
  }, [])

  useEffect(() => {
    const scroll = scrollEl.current
    const content = contentEl.current
    if (!scroll) return
    scroll.addEventListener('scroll', scheduleAutoFollow, { passive: true })
    // The content grows as ledger events arrive; follow on size change even without a scroll event.
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(scheduleAutoFollow) : null
    if (content) observer?.observe(content)
    observer?.observe(scroll)
    // Ref callbacks run before effects; catch a late-attached content node as well.
    scheduleAutoFollow()
    return () => {
      scroll.removeEventListener('scroll', scheduleAutoFollow)
      observer?.disconnect()
      if (frame.current !== null) cancelAnimationFrame(frame.current)
      frame.current = null
    }
  }, [scheduleAutoFollow])

  return { scrollRef, contentRef, showButton, scrollToBottom }
}
