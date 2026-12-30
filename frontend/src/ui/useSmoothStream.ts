import { useEffect, useRef, useState } from 'react'
import { prefersStill } from './continuity'

export interface SmoothStreamResult {
  readonly visible: string
  readonly stable: string
  readonly tail: string
  readonly streaming: boolean
}

function nextStepSize(backlog: number): number {
  if (backlog > 180) return Math.ceil(backlog * 0.28)
  if (backlog > 80) return 10
  if (backlog > 36) return 5
  if (backlog > 14) return 3
  return 2
}

/**
 * Episode 030 · Adaptive rAF cadence for AI streaming prose.
 * Smooths bursty token chunks into calm reading pace with zero layout shift
 * and exposes a short trailing slice for subtle blur-in/opacity arrival.
 */
export function useSmoothStream(text: string, active: boolean): SmoothStreamResult {
  const bypass = !active || prefersStill() || import.meta.env.MODE === 'test'
  const [cursor, setCursor] = useState(() => (bypass ? text.length : 0))
  const targetRef = useRef(text)
  const cursorRef = useRef(cursor)
  targetRef.current = text

  useEffect(() => {
    if (bypass) {
      cursorRef.current = text.length
      setCursor(text.length)
      return
    }
    if (text.length < cursorRef.current) {
      cursorRef.current = text.length
      setCursor(text.length)
      return
    }
    if (cursorRef.current >= text.length) return

    let frame = 0
    const tick = () => {
      const target = targetRef.current
      const backlog = target.length - cursorRef.current
      if (backlog <= 0) return
      const step = nextStepSize(backlog)
      const next = Math.min(target.length, cursorRef.current + step)
      cursorRef.current = next
      setCursor(next)
      if (next < target.length) frame = window.requestAnimationFrame(tick)
    }
    frame = window.requestAnimationFrame(tick)
    return () => {
      if (frame) window.cancelAnimationFrame(frame)
    }
  }, [bypass, text])

  if (bypass || cursor >= text.length) {
    return { visible: text, stable: text, tail: '', streaming: false }
  }
  const visible = text.slice(0, cursor)
  const tailLen = Math.min(10, Math.max(0, visible.length))
  const split = Math.max(0, visible.length - tailLen)
  return {
    visible,
    stable: visible.slice(0, split),
    tail: visible.slice(split),
    streaming: true,
  }
}
