/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__TaskTimeline.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:164 (data-act="pick-copy")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Progress timeline: the ledger events of one task, oldest first, heartbeats dropped.
 * spec-lib-25-kanban / COMPONENTS.md: the real `worker`/`tool` ledger events get the same
 * WorkerStatusStrip / ToolActivityCard density as the process cards in the dialogue boards.
 * No diff module is invented: `CodeChangeCard` needs a real path/+N·−M event schema.
 */

import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronRight, Wrench } from 'lucide-react'
import type { TaskEventDto } from '../../contracts/api'
import { actorLabel, eventLabel, formatClock, isHeartbeatEvent, sortEvents } from '../../lib/labels'
import { InlineMarkdown } from '../../lib/markdown'
import { AnimatePresence, dialogueMotion, dialogueTransition, motion, useReduceMotion } from './boardMotion'

export const TIMELINE_COLLAPSED = 8

/** Ledger kinds that are real worker/tool activity rather than ordinary prose steps. */
export const TOOL_EVENT_KINDS: readonly string[] = ['job_leased']

export function isToolEvent(kind: string): boolean {
  return TOOL_EVENT_KINDS.includes(kind)
}

/** The current DTO has no running flag; a recorded ledger event is therefore a finished step. */
export function isToolEventRunning(_event: TaskEventDto): boolean {
  return false
}

export function visibleEvents(events: readonly TaskEventDto[]): TaskEventDto[] {
  return sortEvents(events).filter((event) => !isHeartbeatEvent(event.kind))
}

/** The last worker/tool ledger line summarised: "正在做什么" for the strip. */
export function processActivity(events: readonly TaskEventDto[]): { readonly kind: string; readonly summary: string; readonly actor: string } | null {
  const steps = visibleEvents(events)
  const last = [...steps].reverse().find((event) => isToolEvent(event.kind))
  return last ? { kind: last.kind, summary: last.summary, actor: last.actor } : null
}

/** M2 · one human-readable line, at most 60 Han characters (counted as characters elsewhere too). */
export function toolLine(summary: string): string {
  const clean = summary.replace(/\s+/g, ' ').trim()
  return [...clean].length <= 60 ? clean : `${[...clean].slice(0, 59).join('')}…`
}

function ToolActivityCard({ event }: { readonly event: TaskEventDto }) {
  const reduce = useReduceMotion()
  const [open, setOpen] = useState(false)
  // A running tool opens once; after the user toggles, later events never force it open again.
  const userToggled = useRef(false)
  const autoExpanded = useRef(false)
  useEffect(() => {
    if (autoExpanded.current || userToggled.current) return
    autoExpanded.current = true
    setOpen(true)
  }, [])
  const toggle = () => {
    userToggled.current = true
    setOpen((value) => !value)
  }
  const label = event.kind.replace(/_/g, ' ')
  // The ledger event is a finished step: STATES.md says tool completion loses the live dot.
  // Only an event kind carrying an explicit running status may show 进行中 + live.
  const running = isToolEventRunning(event)
  return (
    <div className="tool-activity-card" data-event-kind={event.kind} data-tool-card-open={open}>
      <button type="button" className="tool-activity-card__head" aria-expanded={open} onClick={toggle}>
        <Wrench size={14} aria-hidden="true" />
        <span className="tool-activity-card__name">{label}</span>
        <span className="tool-activity-card__line">{toolLine(event.summary)}</span>
        {running ? <span className="tool-activity-card__live" aria-label="进行中"><i aria-hidden="true" />进行中</span> : null}
        <ChevronRight size={13} className="tool-activity-card__chevron" aria-hidden="true" />
      </button>
      <AnimatePresence initial={false}>
        {open ? (
          <motion.div
            key="tool-detail"
            className="tool-activity-card__detail"
            initial={reduce ? false : dialogueMotion.strip.initial}
            animate={dialogueMotion.strip.animate}
            exit={dialogueMotion.strip.exit}
            transition={dialogueTransition('content', reduce)}
          >
            <div className="tool-activity-card__body">{eventLabel(event.kind)} · <InlineMarkdown text={event.summary} /></div>
          </motion.div>
        ) : null}
      </AnimatePresence>
      <button type="button" className="tool-activity-card__toggle" aria-expanded={open} onClick={toggle}>{open ? '收起' : '展开'}</button>
    </div>
  )
}

export function TaskTimeline({ events }: { readonly events: readonly TaskEventDto[] }) {
  const steps = useMemo(() => visibleEvents(events), [events])
  const [expanded, setExpanded] = useState(false)
  const hidden = Math.max(0, steps.length - TIMELINE_COLLAPSED)
  // Expanded shows the whole list; collapsed shows the most recent steps, still in time order.
  const shown = expanded ? steps : steps.slice(hidden)
  const activity = useMemo(() => processActivity(events), [events])
  const worker = activity?.actor.startsWith('wrk_') ? activity.actor : null
  if (steps.length === 0) {
    return <p className="timeline__empty" data-task-timeline="empty">还没有执行步骤。</p>
  }
  return (
    <div className="timeline" data-task-timeline={expanded ? 'expanded' : 'collapsed'}>
      {activity ? (
        <div className="worker-strip" data-task-worker-strip>
          <Wrench size={14} aria-hidden="true" />
          <span>工作机 {worker ? <strong>{worker}</strong> : null} · 执行中</span>
          <span className="worker-strip__live"><i aria-hidden="true" />实时</span>
        </div>
      ) : null}
      <ol className="timeline__list">
        {shown.map((event) => {
          if (isToolEvent(event.kind)) {
            return <li key={event.id} className="timeline__step is-tool" data-event-kind={event.kind}><span className="timeline__kind">{eventLabel(event.kind)}</span><span className="timeline__summary"><ToolActivityCard event={event} /></span></li>
          }
          const actor = actorLabel(event.actor)
          const time = formatClock(event.occurred_at)
          return (
            <li key={event.id} className="timeline__step" data-event-kind={event.kind}>
              <span className="timeline__kind">{eventLabel(event.kind)}</span>
              <span className="timeline__summary"><InlineMarkdown text={event.summary} /></span>
              {actor ? <span className="timeline__actor">{actor}</span> : null}
              {time ? <time className="timeline__time" dateTime={event.occurred_at}>{time}</time> : null}
            </li>
          )
        })}
      </ol>
      {hidden > 0 ? (
        <button type="button" className="pivot-btn timeline__toggle" aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}>
          {expanded ? '收起' : `展开全部 ${steps.length} 条`}
        </button>
      ) : null}
    </div>
  )
}
