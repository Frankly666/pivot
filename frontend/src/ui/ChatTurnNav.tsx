import { useEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { computeFloatingPosition, listenOutsideScrollDismiss } from './floatingCollision'
import './chatTurnNav.css'

const MAX_DIRECT_DOTS = 12
const LEAVE_BUFFER_MS = 220

export interface ChatTurnNavSource {
  readonly id: string
  readonly question: string
  readonly preview: string
  readonly timeLabel?: string
}

export interface ChatTurnNavEntry {
  readonly id: string
  readonly index: number
  readonly question: string
  readonly preview: string
  readonly timeLabel: string
  readonly compressed: boolean
}

export function buildChatTurnNavEntries(
  turns: readonly ChatTurnNavSource[],
  activeIndex: number,
): readonly ChatTurnNavEntry[] {
  const total = turns.length
  const safeActive = Math.max(0, Math.min(total - 1, activeIndex))
  return turns.map((turn, index) => ({
    id: turn.id,
    index,
    question: turn.question.slice(0, 72) || '提问',
    preview: turn.preview.slice(0, 140) || '等待回复…',
    timeLabel: turn.timeLabel ?? '',
    compressed: total > MAX_DIRECT_DOTS && Math.abs(index - safeActive) > 3,
  }))
}

export function ChatTurnNav({
  turns,
  scrollRef,
  itemSelector,
  targetContainerRef,
  variant = 'page',
  dataAttr = 'chat',
  ariaLabel = '对话快速导航',
}: {
  readonly turns: readonly ChatTurnNavSource[]
  readonly scrollRef: RefObject<HTMLElement | null>
  readonly itemSelector: (id: string) => string
  readonly targetContainerRef?: RefObject<HTMLElement | null>
  readonly variant?: 'page' | 'stage'
  readonly dataAttr?: 'daily' | 'chat'
  readonly ariaLabel?: string
}) {
  const [activeIndex, setActiveIndex] = useState(() => Math.max(0, turns.length - 1))
  const [hovered, setHovered] = useState<{ entry: ChatTurnNavEntry; left: number; top: number } | null>(null)
  const closeTimer = useRef<number | null>(null)
  const tipRef = useRef<HTMLDivElement | null>(null)

  const entries = useMemo(() => buildChatTurnNavEntries(turns, activeIndex), [turns, activeIndex])

  useEffect(() => {
    setActiveIndex((prev) => Math.max(0, Math.min(turns.length - 1, prev)))
  }, [turns.length])

  useEffect(() => {
    const scroller = scrollRef.current
    if (!scroller || turns.length === 0) return
    let raf = 0
    const sync = () => {
      raf = 0
      const root = targetContainerRef?.current ?? scroller
      const hostRect = scroller.getBoundingClientRect()
      const anchorY = hostRect.top + hostRect.height * 0.32
      let bestIdx = 0
      let bestDist = Infinity
      for (let i = 0; i < turns.length; i += 1) {
        const node = root.querySelector<HTMLElement>(itemSelector(turns[i].id))
        if (!node) continue
        const rect = node.getBoundingClientRect()
        if (rect.top <= anchorY && rect.bottom >= hostRect.top) {
          bestIdx = i
          bestDist = 0
        } else {
          const dist = Math.abs(rect.top - anchorY)
          if (bestDist > 0 && dist < bestDist) {
            bestDist = dist
            bestIdx = i
          }
        }
      }
      setActiveIndex((prev) => (prev === bestIdx ? prev : bestIdx))
    }
    const schedule = () => { if (!raf) raf = requestAnimationFrame(sync) }
    sync()
    scroller.addEventListener('scroll', schedule, { passive: true })
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null
    ro?.observe(scroller)
    return () => {
      scroller.removeEventListener('scroll', schedule)
      ro?.disconnect()
      if (raf) cancelAnimationFrame(raf)
    }
  }, [itemSelector, scrollRef, targetContainerRef, turns])

  useEffect(() => {
    if (!hovered) return
    return listenOutsideScrollDismiss(tipRef.current, () => setHovered(null))
  }, [hovered])

  useEffect(() => () => {
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
  }, [])

  if (turns.length === 0) return null

  const cancelClose = () => {
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current)
      closeTimer.current = null
    }
  }

  const scheduleClose = () => {
    cancelClose()
    closeTimer.current = window.setTimeout(() => {
      closeTimer.current = null
      setHovered(null)
    }, LEAVE_BUFFER_MS)
  }

  const openTip = (entry: ChatTurnNavEntry, target: HTMLElement) => {
    cancelClose()
    const rect = target.getBoundingClientRect()
    const placed = computeFloatingPosition({
      trigger: rect,
      floating: { width: 288, height: 138 },
      viewport: { width: window.innerWidth, height: window.innerHeight },
      placement: variant === 'stage' ? 'left-start' : 'right-start',
      gap: variant === 'stage' ? 14 : 12,
      inset: 16,
    })
    setHovered({ entry, left: placed.left, top: placed.top })
  }

  const jump = (entry: ChatTurnNavEntry) => {
    const root = targetContainerRef?.current ?? scrollRef.current
    const target = root?.querySelector<HTMLElement>(itemSelector(entry.id))
    const reduced = document.documentElement.dataset.reducedMotion === 'true'
      || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    target?.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' })
    setActiveIndex(entry.index)
  }

  const total = entries.length
  const navProps = dataAttr === 'daily' ? { 'data-daily-turn-nav': '' } : { 'data-chat-turn-nav': '' }
  return (
    <nav className={`chat-turn-nav chat-turn-nav--${variant}`} aria-label={ariaLabel} {...navProps}>
      <div className="chat-turn-nav__rail">
        {entries.map((entry) => {
          const isActive = entry.index === activeIndex
          const isHovered = hovered?.entry.id === entry.id
          return (
            <button
              key={entry.id}
              type="button"
              className={`chat-turn-nav__item${entry.compressed ? ' is-bar' : ' is-dot'}${isActive ? ' is-active' : ''}${isHovered ? ' is-hovered' : ''}`}
              aria-label={`第 ${entry.index + 1}/${total} 轮：${entry.question}`}
              aria-current={isActive ? 'location' : undefined}
              onPointerEnter={(e) => openTip(entry, e.currentTarget)}
              onFocus={(e) => openTip(entry, e.currentTarget)}
              onPointerLeave={scheduleClose}
              onBlur={scheduleClose}
              onClick={() => jump(entry)}
            >
              <span className="chat-turn-nav__mark" aria-hidden="true" />
            </button>
          )
        })}
      </div>
      {hovered && typeof document !== 'undefined' && import.meta.env.MODE !== 'test'
        ? createPortal(
            <div
              ref={tipRef}
              className="chat-turn-nav__tip"
              role="tooltip"
              style={{ left: hovered.left, top: hovered.top } as CSSProperties}
              onPointerEnter={cancelClose}
              onPointerLeave={scheduleClose}
            >
              <p className="chat-turn-nav__q">{hovered.entry.question}</p>
              <p className="chat-turn-nav__a">{hovered.entry.preview}</p>
              <div className="chat-turn-nav__meta">
                <span>{hovered.entry.index + 1}/{total}</span>
                {hovered.entry.timeLabel && <time>{hovered.entry.timeLabel}</time>}
              </div>
            </div>,
            document.body,
          )
        : null}
    </nav>
  )
}
