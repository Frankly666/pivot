import { useMemo, type RefObject } from 'react'
import { buildChatTurnNavEntries, ChatTurnNav, type ChatTurnNavEntry } from '../../ui/ChatTurnNav'
import type { DailyTurn } from './DailyTurnView'

export type TurnNavEntry = ChatTurnNavEntry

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

function toSources(turns: readonly DailyTurn[]) {
  return turns.map((turn) => {
    const qRaw = turn.user?.text ? stripMarkdown(turn.user.text) : '助手回复'
    const aRaw = turn.assistant?.text ? stripMarkdown(turn.assistant.text) : ''
    return {
      id: turn.id,
      question: qRaw.slice(0, 72) || '提问',
      preview: aRaw.slice(0, 140) || (turn.assistant ? '已完成操作' : '等待回复…'),
      timeLabel: formatTurnClock(turn.user?.created_at ?? turn.assistant?.created_at),
    }
  })
}

export function buildTurnNavEntries(turns: readonly DailyTurn[], activeIndex: number): readonly TurnNavEntry[] {
  return buildChatTurnNavEntries(toSources(turns), activeIndex)
}

const selectDailyTurn = (id: string) => {
  const esc = typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(id) : id
  return `[data-daily-turn="${esc}"]`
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
  const sources = useMemo(() => toSources(turns), [turns])
  if (turns.length < 2) return null
  return (
    <ChatTurnNav
      turns={sources}
      scrollRef={scrollRef}
      targetContainerRef={columnRef}
      itemSelector={selectDailyTurn}
      variant="page"
      dataAttr="daily"
      ariaLabel="对话快速导航"
    />
  )
}
