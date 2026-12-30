import { useEffect, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { createPortal } from 'react-dom'
import { computeFloatingPosition, listenOutsideScrollDismiss } from './floatingCollision'
import { HOVER_TIMING, useHoverGroup } from './hoverIntent'
import './overflowCraft.css'

/**
 * Episode 029 · Smart middle truncation for filenames, IDs, and paths.
 * Keeps prefix, tail token, and file extension distinct when prefixes match.
 */
export function middleTruncate(value: string, maxChars = 28): string {
  if (value.length <= maxChars || maxChars < 8) return value
  const dot = value.lastIndexOf('.')
  const hasExt = dot > value.length - 8 && dot > 0
  const ext = hasExt ? value.slice(dot) : ''
  const stem = hasExt ? value.slice(0, dot) : value
  const budget = Math.max(4, maxChars - ext.length - 1)
  const head = Math.max(2, Math.ceil(budget * 0.56))
  const tail = Math.max(2, budget - head)
  if (head + tail >= stem.length) return value
  return `${stem.slice(0, head)}…${stem.slice(stem.length - tail)}${ext}`
}

/**
 * Episode 029 · Shows a body-portaled tooltip ONLY when the text actually truncates.
 * Uses Ep 025 warm-start group delay (450ms initial, 0ms adjacent) and Ep 026 avoidance.
 */
export function OverflowText({
  text,
  middle,
  maxChars = 32,
  groupId = 'overflow-tooltips',
  className,
}: {
  text: string
  middle?: boolean
  maxChars?: number
  groupId?: string
  className?: string
}) {
  const ref = useRef<HTMLSpanElement | null>(null)
  const hover = useHoverGroup(groupId, { delayMs: HOVER_TIMING.initialDelayMs, closeBufferMs: 120 })
  const [truncated, setTruncated] = useState(false)
  const [pos, setPos] = useState<{ left: number; top: number; ox: string; oy: string } | null>(null)

  const display = middle ? middleTruncate(text, maxChars) : text
  const isMiddleShortened = middle && display !== text

  const measureAndEnter = () => {
    const el = ref.current
    if (!el) return
    const clipped = isMiddleShortened || el.scrollWidth > el.clientWidth + 1
    setTruncated(clipped)
    if (clipped) hover.enter()
  }

  useEffect(() => {
    if (!hover.open || !truncated || !ref.current) {
      setPos(null)
      return
    }
    const update = () => {
      const el = ref.current
      if (!el) return
      const rect = el.getBoundingClientRect()
      const placed = computeFloatingPosition({
        trigger: rect,
        floating: { width: Math.min(340, Math.max(120, text.length * 7.5 + 18)), height: 34 },
        viewport: { width: window.innerWidth, height: window.innerHeight },
        placement: 'top-start',
        gap: 6,
        inset: 16,
      })
      setPos({ left: placed.left, top: placed.top, ox: placed.originX, oy: placed.originY })
    }
    update()
    return listenOutsideScrollDismiss(null, hover.closeNow, ref.current)
  }, [hover.closeNow, hover.open, text.length, truncated])

  const tooltipStyle: CSSProperties | undefined = pos
    ? ({
        left: pos.left,
        top: pos.top,
        '--p2-tip-origin-x': pos.ox,
        '--p2-tip-origin-y': pos.oy,
      } as CSSProperties)
    : undefined

  return (
    <>
      <span
        ref={ref}
        className={`p2-overflow-text${className ? ` ${className}` : ''}`}
        onPointerEnter={measureAndEnter}
        onPointerLeave={hover.leave}
        onFocus={measureAndEnter}
        onBlur={hover.closeNow}
        data-overflow-text=""
      >
        {display}
      </span>
      {hover.open && truncated && pos && typeof document !== 'undefined'
        ? createPortal(
            <span className="p2-overflow-tooltip" role="tooltip" style={tooltipStyle}>
              {text}
            </span>,
            document.body,
          )
        : null}
    </>
  )
}

/**
 * Episode 029 · Tracks scroll bounds and toggles `data-fade-start` / `data-fade-end`
 * so the 40px edge mask disappears at either boundary.
 */
export function useScrollFade(
  ref: RefObject<HTMLElement | null>,
  axis: 'x' | 'y' = 'x',
  deps: readonly unknown[] = [],
) {
  useEffect(() => {
    const el = ref.current
    if (!el) return
    let rafId = 0
    const sync = () => {
      rafId = 0
      const hasStart = axis === 'x' ? el.scrollLeft > 2 : el.scrollTop > 2
      const hasEnd = axis === 'x'
        ? el.scrollLeft + el.clientWidth < el.scrollWidth - 2
        : el.scrollTop + el.clientHeight < el.scrollHeight - 2
      el.dataset.fadeStart = hasStart ? 'true' : 'false'
      el.dataset.fadeEnd = hasEnd ? 'true' : 'false'
    }
    const schedule = () => {
      if (rafId) return
      rafId = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(sync) : (sync(), 0)
    }
    sync()
    el.addEventListener('scroll', schedule, { passive: true })
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null
    ro?.observe(el)
    return () => {
      if (rafId && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafId)
      el.removeEventListener('scroll', schedule)
      ro?.disconnect()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [axis, ref, ...deps])
}

export type VerticalScrollFade = 'top' | 'bottom' | 'both' | 'none'

export interface VerticalScrollFadeState<T extends HTMLElement = HTMLElement> {
  readonly ref: RefObject<T | null>
  readonly dataAttrs: {
    readonly 'data-scroll-fade-v': VerticalScrollFade
    readonly 'data-can-scroll-up': 'true' | undefined
    readonly 'data-can-scroll-down': 'true' | undefined
  }
  readonly dataScrollFadeV: VerticalScrollFade
  readonly canScrollUp: boolean
  readonly canScrollDown: boolean
  readonly overflow: number
  readonly ['data-scroll-fade-v']: VerticalScrollFade
  readonly ['data-can-scroll-up']: 'true' | undefined
  readonly ['data-can-scroll-down']: 'true' | undefined
}

export function computeVerticalScrollFadeState(scrollTop: number, clientHeight: number, scrollHeight: number) {
  const top = Number.isFinite(scrollTop) ? scrollTop : 0
  const viewport = Number.isFinite(clientHeight) ? clientHeight : 0
  const content = Number.isFinite(scrollHeight) ? scrollHeight : viewport
  const overflow = Math.max(0, content - viewport)
  return {
    canScrollUp: top > 1,
    canScrollDown: top < overflow - 1,
    overflow,
  }
}

/** Episode 008 · Vertical edge fade with a 24px mask that collapses at bounds. */
export function useVerticalScrollFade<T extends HTMLElement = HTMLElement>(
  suppliedRef?: RefObject<T | null>,
  deps: readonly unknown[] = [],
): VerticalScrollFadeState<T> {
  const ownRef = useRef<T | null>(null)
  const ref = suppliedRef ?? ownRef
  const [state, setState] = useState({ canScrollUp: false, canScrollDown: false, overflow: 0 })
  useEffect(() => {
    const element = ref.current
    if (!element) return
    let rafId = 0
    const sync = () => {
      rafId = 0
      const { canScrollUp, canScrollDown, overflow } = computeVerticalScrollFadeState(element.scrollTop, element.clientHeight, element.scrollHeight)
      setState(previous => previous.canScrollUp === canScrollUp && previous.canScrollDown === canScrollDown && previous.overflow === overflow
        ? previous : { canScrollUp, canScrollDown, overflow })
    }
    const schedule = () => {
      if (rafId) return
      rafId = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(sync) : (sync(), 0)
    }
    sync()
    element.addEventListener('scroll', schedule, { passive: true })
    const resize = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null
    resize?.observe(element)
    return () => {
      if (rafId && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafId)
      element.removeEventListener('scroll', schedule)
      resize?.disconnect()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ref, ...deps])
  const dataScrollFadeV: VerticalScrollFade = state.canScrollUp
    ? state.canScrollDown ? 'both' : 'top'
    : state.canScrollDown ? 'bottom' : 'none'
  const dataAttrs = {
    'data-scroll-fade-v': dataScrollFadeV,
    'data-can-scroll-up': state.canScrollUp ? 'true' as const : undefined,
    'data-can-scroll-down': state.canScrollDown ? 'true' as const : undefined,
  } as const
  return {
    ref, dataAttrs, dataScrollFadeV, canScrollUp: state.canScrollUp,
    canScrollDown: state.canScrollDown, overflow: state.overflow,
    'data-scroll-fade-v': dataScrollFadeV,
    'data-can-scroll-up': dataAttrs['data-can-scroll-up'],
    'data-can-scroll-down': dataAttrs['data-can-scroll-down'],
  }
}

export function VerticalScrollCue({ canScrollUp, canScrollDown, overflow, className = '' }: {
  readonly canScrollUp: boolean
  readonly canScrollDown: boolean
  readonly overflow: number
  readonly className?: string
}) {
  if (overflow <= 120 || (!canScrollUp && !canScrollDown)) return null
  const downward = canScrollDown
  return <span className={`p2-vertical-scroll-cue${className ? ` ${className}` : ''}`} data-direction={downward ? 'down' : 'up'} aria-hidden="true">
    {downward ? <ChevronDown size={13} strokeWidth={1.6} /> : <ChevronUp size={13} strokeWidth={1.6} />}
  </span>
}
