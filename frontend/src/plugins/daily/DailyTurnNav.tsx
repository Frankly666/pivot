import { useEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { computeFloatingPosition } from '../../ui/floatingCollision'
import type { DailyTurn } from './DailyTurnView'
import './dailyTurnNav.css'

const MAX_DIRECT_DOTS = 12

export interface TurnNavEntry {
  readonly id: string
  readonly index: number
  readonly question: string
  readonly preview: string
  readonly timeLabel: string
  readonly compressed: boolean
}

function stripMarkdown(raw: string): string {
  return raw
    .replace(/```[\s\S]*?```/g, '[代码块]')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$/gm, '')
    .replace(/\|/g, ' ')
    .replace(/^[#>*\-\d.]+\s+/gm, '')
    .replace(/[*_~]+/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

export function formatTurnClock(iso?: string): string {
  if (!iso) return ''
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return ''
  const d = new Date(ms)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

/**
 * Selects visible indicators so long conversations keep distant turns as
 * compressed vertical bars and nearby turns as circular dots.
 */
export function buildTurnNavEntries(turns: readonly DailyTurn[], activeIndex: number): readonly TurnNavEntry[] {
  const total = turns.length
  const safeActive = Math.max(0, Math.min(total - 1, activeIndex))
  return turns.map((turn, index) => {
    const distance = Math.abs(index - safeActive)
    const compressed = total > MAX_DIRECT_DOTS && distance > 3
    const qRaw = turn.user?.text ? stripMarkdown(turn.user.text) : '助手回复'
    const aRaw = turn.assistant?.text ? stripMarkdown(turn.assistant.text) : ''
    return {
      id: turn.id,
      index,
      question: qRaw.slice(0, 72) || '提问',
      preview: aRaw.slice(0, 140) || (turn.assistant ? '已完成操作' : '等待回复…'),
      timeLabel: formatTurnClock(turn.user?.created_at ?? turn.assistant?.created_at),
      compressed,
    }
  })
}

export function DailyTurnNav({
  turns,
  scrollRef,
  columnRef,
}: {
  readonly turns: readonly DailyTurn[]
  readonly scrollRef: RefObject<HTMLElement | null>
  readonly columnRef: RefObject<HTMLElement | null>
}) {
  const [activeIndex, setActiveIndex] = useState(() => Math.max(0, turns.length - 1))
  const [hovered, setHovered] = useState<{ entry: TurnNavEntry; left: number; top: number } | null>(null)
  const closeTimer = useRef<number | null>(null)

  const entries = useMemo(() => buildTurnNavEntries(turns, activeIndex), [turns, activeIndex])

  useEffect(() => {
    setActiveIndex((prev) => Math.max(0, Math.min(turns.length - 1, prev)))
  }, [turns.length])

  useEffect(() => {
    const scroller = scrollRef.current
    if (!scroller || turns.length === 0) return
    let raf = 0
    const sync = () => {
      raf = 0
      const column = columnRef.current
      if (!column) return
      const nodes = Array.from(column.querySelectorAll<HTMLElement>('[data-daily-turn]'))
      if (!nodes.length) return
      const hostRect = scroller.getBoundingClientRect()
      const anchorY = hostRect.top + hostRect.height * 0.32
      let bestIdx = 0
      let bestDist = Infinity
      for (let i = 0; i < nodes.length; i += 1) {
        const rect = nodes[i].getBoundingClientRect()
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
    const schedule = () => {
      if (raf) return
      raf = requestAnimationFrame(sync)
    }
    sync()
    scroller.addEventListener('scroll', schedule, { passive: true })
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null
    ro?.observe(scroller)
    return () => {
      scroller.removeEventListener('scroll', schedule)
      ro?.disconnect()
      if (raf) cancelAnimationFrame(raf)
    }
  }, [columnRef, scrollRef, turns.length])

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
    }, 120)
  }

  const openTip = (entry: TurnNavEntry, target: HTMLElement) => {
    cancelClose()
    const rect = target.getBoundingClientRect()
    const placed = computeFloatingPosition({
      trigger: rect,
      floating: { width: 292, height: 142 },
      viewport: { width: window.innerWidth, height: window.innerHeight },
      placement: 'right-start',
      gap: 14,
      inset: 16,
    })
    setHovered({ entry, left: placed.left, top: placed.top })
  }

  const jump = (entry: TurnNavEntry) => {
    const esc = typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(entry.id) : entry.id
    const target = columnRef.current?.querySelector<HTMLElement>(`[data-daily-turn="${esc}"]`)
    const reduced = document.documentElement.dataset.reducedMotion === 'true'
      || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    target?.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' })
    setActiveIndex(entry.index)
  }

  const total = entries.length
  return (
    <nav className="daily-turn-nav" aria-label="对话快速导航" data-daily-turn-nav="">
      <div className="daily-turn-nav__rail">
        {entries.map((entry) => {
          const isActive = entry.index === activeIndex
          const isHovered = hovered?.entry.id === entry.id
          return (
            <button
              key={entry.id}
              type="button"
              className={`daily-turn-nav__item${entry.compressed ? ' is-bar' : ' is-dot'}${isActive ? ' is-active' : ''}${isHovered ? ' is-hovered' : ''}`}
              aria-label={`第 ${entry.index + 1}/${total} 轮：${entry.question}`}
              aria-current={isActive ? 'location' : undefined}
              onPointerEnter={(e) => openTip(entry, e.currentTarget)}
              onFocus={(e) => openTip(entry, e.currentTarget)}
              onPointerLeave={scheduleClose}
              onBlur={scheduleClose}
              onClick={() => jump(entry)}
            >
              <span className="daily-turn-nav__mark" aria-hidden="true" />
            </button>
          )
        })}
      </div>
      {hovered && typeof document !== 'undefined' && import.meta.env.MODE !== 'test'
        ? createPortal(
            <div
              className="daily-turn-nav__tip"
              role="tooltip"
              style={{ left: hovered.left, top: hovered.top } as CSSProperties}
              onPointerEnter={cancelClose}
              onPointerLeave={scheduleClose}
            >
              <p className="daily-turn-nav__q">{hovered.entry.question}</p>
              <p className="daily-turn-nav__a">{hovered.entry.preview}</p>
              <div className="daily-turn-nav__meta">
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
