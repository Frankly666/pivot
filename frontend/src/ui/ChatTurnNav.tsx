import { useEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { computeFloatingPosition, listenOutsideScrollDismiss } from './floatingCollision'
import './chatTurnNav.css'

const MAX_DIRECT_DOTS = 12
const HOVER_DELAY_MS = 140
const LEAVE_BUFFER_MS = 220
const HIGHLIGHT_MS = 1200

export interface ChatTurnNavSource { readonly id: string; readonly question: string; readonly preview: string; readonly timeLabel?: string }
export interface ChatTurnNavEntry extends ChatTurnNavSource { readonly index: number; readonly compressed: boolean }

export function buildChatTurnNavEntries(turns: readonly ChatTurnNavSource[], activeIndex: number): readonly ChatTurnNavEntry[] {
  const safeActive = Math.max(0, Math.min(turns.length - 1, activeIndex))
  return turns.map((turn, index) => ({ ...turn, index, question: turn.question.slice(0, 72) || '提问', preview: turn.preview.slice(0, 140) || '等待回复…', timeLabel: turn.timeLabel ?? '', compressed: turns.length > MAX_DIRECT_DOTS && Math.abs(index - safeActive) > 3 }))
}

interface Hovered { readonly entry: ChatTurnNavEntry; readonly left: number; readonly top: number; readonly trigger: HTMLElement }
export function ChatTurnNav({ turns, scrollRef, itemSelector, targetContainerRef, variant = 'page', dataAttr = 'chat', ariaLabel = '对话快速导航' }: {
  readonly turns: readonly ChatTurnNavSource[]; readonly scrollRef: RefObject<HTMLElement | null>; readonly itemSelector: (id: string) => string
  readonly targetContainerRef?: RefObject<HTMLElement | null>; readonly variant?: 'page' | 'stage'; readonly dataAttr?: 'daily' | 'chat'; readonly ariaLabel?: string
}) {
  const [activeIndex, setActiveIndex] = useState(() => Math.max(0, turns.length - 1))
  const [hovered, setHovered] = useState<Hovered | null>(null)
  const openTimer = useRef<number | null>(null)
  const closeTimer = useRef<number | null>(null)
  const tipRef = useRef<HTMLDivElement | null>(null)
  const highlightTimer = useRef<number | null>(null)
  const highlightedTarget = useRef<HTMLElement | null>(null)
  const entries = useMemo(() => buildChatTurnNavEntries(turns, activeIndex), [turns, activeIndex])

  useEffect(() => setActiveIndex(prev => Math.max(0, Math.min(turns.length - 1, prev))), [turns.length])
  useEffect(() => {
    const scroller = scrollRef.current
    if (!scroller || !turns.length) return
    let raf = 0
    const sync = () => {
      raf = 0
      const root = targetContainerRef?.current ?? scroller
      const host = scroller.getBoundingClientRect(), anchor = host.top + host.height * 0.32
      let best = 0, distance = Infinity
      turns.forEach((turn, index) => {
        const node = root.querySelector<HTMLElement>(itemSelector(turn.id)); if (!node) return
        const rect = node.getBoundingClientRect(), next = rect.top <= anchor && rect.bottom >= host.top ? 0 : Math.abs(rect.top - anchor)
        if (next < distance) { distance = next; best = index }
      })
      setActiveIndex(prev => prev === best ? prev : best)
    }
    const schedule = () => { if (!raf) raf = requestAnimationFrame(sync) }
    sync(); scroller.addEventListener('scroll', schedule, { passive: true })
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null; observer?.observe(scroller)
    return () => { scroller.removeEventListener('scroll', schedule); observer?.disconnect(); if (raf) cancelAnimationFrame(raf) }
  }, [itemSelector, scrollRef, targetContainerRef, turns])
  useEffect(() => {
    if (!hovered) return
    return listenOutsideScrollDismiss(tipRef.current, () => setHovered(null), hovered.trigger)
  }, [hovered])
  useEffect(() => () => {
    if (openTimer.current !== null) window.clearTimeout(openTimer.current)
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
    if (highlightTimer.current !== null) window.clearTimeout(highlightTimer.current)
    highlightedTarget.current?.removeAttribute('data-turn-highlight')
  }, [])
  if (!turns.length) return null
  const cancelClose = () => { if (closeTimer.current !== null) { window.clearTimeout(closeTimer.current); closeTimer.current = null } }
  const scheduleClose = () => {
    if (openTimer.current !== null) { window.clearTimeout(openTimer.current); openTimer.current = null }
    cancelClose(); closeTimer.current = window.setTimeout(() => { closeTimer.current = null; setHovered(null) }, LEAVE_BUFFER_MS)
  }
  const showTip = (entry: ChatTurnNavEntry, target: HTMLElement, immediate = false) => {
    cancelClose(); if (openTimer.current !== null) window.clearTimeout(openTimer.current)
    const open = () => {
      const rect = target.getBoundingClientRect()
      const placed = computeFloatingPosition({ trigger: rect, floating: { width: 288, height: 176 }, viewport: { width: window.innerWidth, height: window.innerHeight }, placement: 'right-start', gap: 14, inset: 16 })
      setHovered({ entry,
        left: Number.isFinite(placed.left) ? placed.left : 0,
        top: Number.isFinite(placed.top) ? placed.top : 0,
        trigger: target }); openTimer.current = null
    }
    if (immediate || hovered) open(); else openTimer.current = window.setTimeout(open, HOVER_DELAY_MS)
  }
  const jump = (entry: ChatTurnNavEntry) => {
    const root = targetContainerRef?.current ?? scrollRef.current
    const target = root?.querySelector<HTMLElement>(itemSelector(entry.id))
    const reduced = document.documentElement.dataset.reducedMotion === 'true' || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    target?.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' })
    if (highlightTimer.current !== null) window.clearTimeout(highlightTimer.current)
    highlightedTarget.current?.removeAttribute('data-turn-highlight')
    if (target) {
      target.dataset.turnHighlight = 'true'
      highlightedTarget.current = target
      highlightTimer.current = window.setTimeout(() => {
        delete target.dataset.turnHighlight
        highlightedTarget.current = null
        highlightTimer.current = null
      }, HIGHLIGHT_MS)
    }
    setActiveIndex(entry.index)
  }
  const navProps = dataAttr === 'daily' ? { 'data-daily-turn-nav': '' } : { 'data-chat-turn-nav': '' }
  return <nav className={`chat-turn-nav chat-turn-nav--${variant}`} aria-label={ariaLabel} {...navProps}>
    <div className="chat-turn-nav__rail">{entries.map(entry => {
      const active = entry.index === activeIndex, hoveredItem = hovered?.entry.id === entry.id
      return <button key={entry.id} type="button" className={`chat-turn-nav__item${entry.compressed ? ' is-bar' : ' is-dot'}${active ? ' is-active' : ''}${hoveredItem ? ' is-hovered' : ''}`}
        aria-label={`第 ${entry.index + 1}/${entries.length} 轮：${entry.question}`} aria-current={active ? 'location' : undefined}
        onPointerEnter={event => showTip(entry, event.currentTarget)} onMouseEnter={event => showTip(entry, event.currentTarget)} onFocus={event => { cancelClose(); showTip(entry, event.currentTarget, true) }}
        onPointerLeave={scheduleClose} onMouseLeave={scheduleClose} onBlur={scheduleClose} onClick={() => jump(entry)}><span className="chat-turn-nav__mark" aria-hidden="true" /></button>
    })}</div>
    {hovered && typeof document !== 'undefined' ? createPortal(<div ref={tipRef} className="chat-turn-nav__tip" role="tooltip" style={{ left: hovered.left, top: hovered.top } as CSSProperties}
      onPointerEnter={cancelClose} onPointerLeave={scheduleClose}>
      <div className="chat-turn-nav__meta"><span>第 {hovered.entry.index + 1} / {entries.length} 轮</span>{hovered.entry.timeLabel && <time>{hovered.entry.timeLabel}</time>}</div>
      <p className="chat-turn-nav__q">{hovered.entry.question}</p><p className="chat-turn-nav__a">{hovered.entry.preview}</p><small className="chat-turn-nav__hint">点击定位</small>
    </div>, document.body) : null}
  </nav>
}
