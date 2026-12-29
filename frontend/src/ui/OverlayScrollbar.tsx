import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { computeFloatingPosition } from './floatingCollision'
import './overlayScrollbar.css'

export interface ScrollRailTick {
  readonly id: string
  /** Optional relative position 0..1; when omitted, measured from `element` / `getElement`. */
  readonly ratio?: number
  readonly element?: HTMLElement | null
  readonly getElement?: () => HTMLElement | null
  readonly kind?: 'turn' | 'match'
  readonly label: string
  readonly preview?: string
  readonly onJump: () => void
}

export const EMPTY_TICKS: readonly ScrollRailTick[] = []
const EMPTY_TICK_RATIOS: Array<{ tick: ScrollRailTick; ratio: number }> = []

/** Episode 032 · Clamps overlay scrollbar thumb size to [32px, 40% of track]. */
export function clampThumbSize(trackSize: number, clientSize: number, scrollSize: number): number {
  if (trackSize <= 0 || scrollSize <= clientSize || scrollSize <= 0) return 0
  const raw = (clientSize / scrollSize) * trackSize
  return Math.max(32, Math.min(raw, trackSize * 0.4))
}

/**
 * Episode 032 · Non-intrusive overlay scrollbar preserving native scroll.
 * - Rest 4px → Hover/drag 8px, 3px edge inset, 16px hit zone, 0.8s auto-fade.
 * - Supports conversation turn rail ticks, search match ticks, and date-group bubble.
 */
export function OverlayScrollbar({
  scrollRef,
  ticks = EMPTY_TICKS,
  groupSelector,
  menuMode,
  className,
}: {
  scrollRef: RefObject<HTMLElement | null>
  ticks?: readonly ScrollRailTick[]
  groupSelector?: string
  menuMode?: boolean
  className?: string
}) {
  const railRef = useRef<HTMLDivElement | null>(null)
  const hideTimer = useRef<number | null>(null)
  const dragRef = useRef<{ startY: number; startScroll: number } | null>(null)

  const [metrics, setMetrics] = useState({ thumbH: 0, thumbTop: 0, scrollable: false, trackH: 0 })
  const [visible, setVisible] = useState(false)
  const [hovered, setHovered] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [tickRatios, setTickRatios] = useState<Array<{ tick: ScrollRailTick; ratio: number }>>([])
  const [activeTick, setActiveTick] = useState<{ tick: ScrollRailTick; left: number; top: number } | null>(null)
  const [bubble, setBubble] = useState<{ text: string; top: number } | null>(null)

  useEffect(() => {
    const el = scrollRef.current
    if (!el) return
    el.classList?.add('p2-native-scroll-hidden')

    const sync = () => {
      const railH = railRef.current?.clientHeight || Math.max(0, (el.clientHeight || 0) - 8)
      const scrollable = (el.scrollHeight || 0) > (el.clientHeight || 0) + 2
      const thumbH = clampThumbSize(railH, el.clientHeight || 0, el.scrollHeight || 0)
      const maxScroll = Math.max(1, (el.scrollHeight || 0) - (el.clientHeight || 0))
      const progress = Math.max(0, Math.min(1, (el.scrollTop || 0) / maxScroll))
      const maxTop = Math.max(0, railH - thumbH)
      const thumbTop = progress * maxTop
      const nextMetrics = { thumbH, thumbTop, scrollable, trackH: railH }
      setMetrics(prev => (
        prev.thumbH === nextMetrics.thumbH
        && prev.thumbTop === nextMetrics.thumbTop
        && prev.scrollable === nextMetrics.scrollable
        && prev.trackH === nextMetrics.trackH
          ? prev
          : nextMetrics
      ))

      if (ticks.length > 0 && el.scrollHeight > 0 && typeof el.getBoundingClientRect === 'function') {
        const hostTop = el.getBoundingClientRect().top
        const nextTicks = ticks.map((tick) => {
          if (typeof tick.ratio === 'number') return { tick, ratio: Math.max(0, Math.min(1, tick.ratio)) }
          const target = tick.element ?? tick.getElement?.()
          if (!target || !target.isConnected || typeof target.getBoundingClientRect !== 'function') return { tick, ratio: 0 }
          const offset = target.getBoundingClientRect().top - hostTop + el.scrollTop
          return { tick, ratio: Math.max(0, Math.min(1, offset / el.scrollHeight)) }
        })
        setTickRatios(prev => (
          prev.length === nextTicks.length
          && prev.every((entry, i) => entry.tick.id === nextTicks[i].tick.id && Math.abs(entry.ratio - nextTicks[i].ratio) < 0.002)
            ? prev
            : nextTicks
        ))
      } else {
        setTickRatios(prev => (prev.length === 0 ? prev : EMPTY_TICK_RATIOS))
      }

      if (groupSelector && scrollable && typeof el.querySelectorAll === 'function' && typeof el.getBoundingClientRect === 'function') {
        const groups = Array.from(el.querySelectorAll<HTMLElement>(groupSelector))
        const hostTop = el.getBoundingClientRect().top
        let current = ''
        for (const node of groups) {
          if (typeof node.getBoundingClientRect !== 'function') continue
          if (node.getBoundingClientRect().top - hostTop <= 48) {
            current = node.dataset?.groupLabel || node.textContent?.trim() || ''
          } else {
            break
          }
        }
        const nextBubble = current ? { text: current, top: thumbTop + thumbH / 2 } : null
        setBubble(prev => {
          if (!prev && !nextBubble) return prev
          if (prev && nextBubble && prev.text === nextBubble.text && prev.top === nextBubble.top) return prev
          return nextBubble
        })
      } else {
        setBubble(prev => (prev === null ? prev : null))
      }
    }

    const onScroll = () => {
      sync()
      setVisible(true)
      if (hideTimer.current !== null) window.clearTimeout(hideTimer.current)
      hideTimer.current = window.setTimeout(() => {
        hideTimer.current = null
        setVisible(false)
      }, 800)
    }

    sync()
    el.addEventListener?.('scroll', onScroll, { passive: true })
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(sync) : null
    ro?.observe(el)
    if (el.firstElementChild) ro?.observe(el.firstElementChild)

    return () => {
      el.removeEventListener?.('scroll', onScroll)
      ro?.disconnect()
      if (hideTimer.current !== null) window.clearTimeout(hideTimer.current)
    }
  }, [groupSelector, scrollRef, ticks])

  const onThumbDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    const el = scrollRef.current
    if (!el || !metrics.scrollable) return
    event.preventDefault()
    event.stopPropagation()
    dragRef.current = { startY: event.clientY, startScroll: el.scrollTop }
    setDragging(true)
    setVisible(true)
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }

  const onThumbMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    const el = scrollRef.current
    if (!drag || !el) return
    const travel = Math.max(1, metrics.trackH - metrics.thumbH)
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight)
    const delta = event.clientY - drag.startY
    el.scrollTop = drag.startScroll + (delta / travel) * maxScroll
  }

  const onThumbUp = () => {
    dragRef.current = null
    setDragging(false)
  }

  const onTrackDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    const el = scrollRef.current
    const rail = railRef.current
    if (!el || !rail || event.target !== rail || !metrics.scrollable) return
    const rect = rail.getBoundingClientRect()
    const clickY = event.clientY - rect.top - metrics.thumbH / 2
    const travel = Math.max(1, metrics.trackH - metrics.thumbH)
    const ratio = Math.max(0, Math.min(1, clickY / travel))
    el.scrollTop = ratio * Math.max(0, el.scrollHeight - el.clientHeight)
  }

  const showTickTip = (tick: ScrollRailTick, target: HTMLElement) => {
    const rect = target.getBoundingClientRect()
    const placed = computeFloatingPosition({
      trigger: rect,
      floating: { width: 248, height: 64 },
      viewport: { width: window.innerWidth, height: window.innerHeight },
      placement: 'left-start',
      gap: 10,
      inset: 16,
    })
    setActiveTick({ tick, left: placed.left, top: placed.top })
  }

  return (
    <div
      ref={railRef}
      className={`p2-scroll-rail${menuMode ? ' p2-scroll-rail--menu' : ''}${className ? ` ${className}` : ''}`}
      data-visible={visible ? 'true' : 'false'}
      data-hovered={hovered ? 'true' : 'false'}
      data-dragging={dragging ? 'true' : 'false'}
      data-hidden={metrics.scrollable ? 'false' : 'true'}
      onPointerEnter={() => setHovered(true)}
      onPointerLeave={() => {
        setHovered(false)
        setActiveTick(null)
      }}
      onPointerDown={onTrackDown}
      aria-hidden={metrics.scrollable ? undefined : true}
    >
      {metrics.scrollable && (
        <>
          {tickRatios.map(({ tick, ratio }) => (
            <button
              key={tick.id}
              type="button"
              className={`p2-scroll-tick${tick.kind === 'match' ? ' p2-scroll-tick--match' : ''}`}
              style={{ top: `${Math.max(2, Math.min(98, ratio * 100))}%` }}
              aria-label={`跳转到：${tick.label}`}
              onPointerEnter={(e) => showTickTip(tick, e.currentTarget)}
              onFocus={(e) => showTickTip(tick, e.currentTarget)}
              onPointerLeave={() => setActiveTick(null)}
              onBlur={() => setActiveTick(null)}
              onClick={(e) => {
                e.stopPropagation()
                tick.onJump()
              }}
            />
          ))}
          <div
            className="p2-scroll-rail__thumb"
            style={{ height: `${metrics.thumbH}px`, top: `${metrics.thumbTop}px` }}
            onPointerDown={onThumbDown}
            onPointerMove={onThumbMove}
            onPointerUp={onThumbUp}
            onPointerCancel={onThumbUp}
          />
          {bubble && (dragging || hovered) && (
            <span className="p2-scroll-bubble" style={{ top: `${bubble.top}px` }} data-scroll-bubble="">
              {bubble.text}
            </span>
          )}
        </>
      )}
      {activeTick && typeof document !== 'undefined'
        ? createPortal(
            <div className="p2-scroll-tip" role="tooltip" style={{ left: activeTick.left, top: activeTick.top }}>
              <p className="p2-scroll-tip__q">{activeTick.tick.label}</p>
              {activeTick.tick.preview && <p className="p2-scroll-tip__a">{activeTick.tick.preview}</p>}
            </div>,
            document.body,
          )
        : null}
    </div>
  )
}
