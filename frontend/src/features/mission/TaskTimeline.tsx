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

import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { ChevronRight, Wrench } from 'lucide-react'
import type { TaskEventDto } from '../../contracts/api'
import { actorLabel, eventLabel, formatClock, isHeartbeatEvent, sortEvents } from '../../lib/labels'
import { InlineMarkdown } from '../../lib/markdown'
import { formatDiffCount, hasDiffCounts, readDiffHint, workGroupFailure, type DiffHint } from './timelineDiff'
import { AnimatePresence, dialogueMotion, dialogueTransition, motion, useReduceMotion } from './boardMotion'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import type { TaskProgress } from './taskFlowModel'
import { TaskProgressStrip, TaskProgressSummary } from './TaskProgressStrip'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import './taskTimeline.css'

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

/** M2 · one human-readable line, at most 60 Han characters (counted as characters elsewhere too). */
export function toolLine(summary: string): string {
  const clean = summary.replace(/\s+/g, ' ').trim()
  return [...clean].length <= 60 ? clean : `${[...clean].slice(0, 59).join('')}…`
}

/** +N/−M when both counts exist (structured DTO preferred). */
export function DiffStatLabel({ hint }: { readonly hint: DiffHint }) {
  if (!hasDiffCounts(hint) || hint.additions === null || hint.deletions === null) {
    return <span className="diff-stat is-unavailable" data-diff-stat="unavailable" aria-label="该事件未上报差异统计">无差异统计</span>
  }
  return (
    <span className="diff-stat" role="group" aria-label={`新增 ${hint.additions}，删除 ${hint.deletions}`} data-diff-stat={hint.structured ? "structured" : "present"} data-diff-source={hint.structured ? "dto" : "summary"}>
      <span className="diff-stat__addition" aria-hidden="true">+{formatDiffCount(hint.additions)}</span>
      <span className="diff-stat__deletion" aria-hidden="true">−{formatDiffCount(hint.deletions)}</span>
    </span>
  )
}

function stepTone(event: TaskEventDto): 'danger' | 'ok' | 'active' | 'neutral' {
  if (workGroupFailure(event.summary) || workGroupFailure(event.kind)) return 'danger'
  if (event.kind === 'completed') return 'ok'
  if (isToolEvent(event.kind)) return 'active'
  return 'neutral'
}

function WorkGroupItems({ event }: { readonly event: TaskEventDto }) {
  const hint = readDiffHint(event)
  const failed = workGroupFailure(event.summary) || workGroupFailure(event.kind)
  const actor = actorLabel(event.actor)
  const time = formatClock(event.occurred_at)
  return (
    <div className="work-group" data-work-group>
      <ul className="work-group__list" data-work-group-items>
        {event.summary.trim() ? (
          <li className={`work-group__item${failed ? ' is-failed' : ''}`} data-work-group-state={failed ? 'failed' : 'done'}>
            <span className="work-group__dot" aria-hidden="true" />
            <span className="work-group__text"><InlineMarkdown text={event.summary} /></span>
            {hint?.path ? <span className="work-group__path">{hint.path}</span> : null}
            {hint ? <DiffStatLabel hint={hint} /> : <span className="diff-stat is-unavailable" data-diff-stat="unavailable" aria-label="该事件未上报差异统计">无差异统计</span>}
            {failed ? <span className="work-group__tag">失败</span> : null}
            {actor ? <span className="work-group__actor">{actor}</span> : null}
            {time ? <time className="work-group__time" dateTime={event.occurred_at}>{time}</time> : null}
          </li>
        ) : (
          <li className="work-group__empty" data-work-group-empty>该事件没有可展开的条目。</li>
        )}
      </ul>
    </div>
  )
}

function ToolActivityCard({ event }: { readonly event: TaskEventDto }) {
  const reduce = useReduceMotion()
  const [open, setOpen] = useState(false)
  const detailId = useId()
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
  const hint = readDiffHint(event)
  // The ledger event is a finished step: STATES.md says tool completion loses the live dot.
  // Only an event kind carrying an explicit running status may show 进行中 + live.
  const running = isToolEventRunning(event)
  const failed = workGroupFailure(event.summary) || workGroupFailure(event.kind)
  return (
    <div className="tool-activity-card" data-event-kind={event.kind} data-tool-card-open={open} data-tone={failed ? 'danger' : 'neutral'}>
      <button type="button" className="tool-activity-card__head" aria-expanded={open} aria-controls={detailId} onClick={toggle}>
        <Wrench size={16} aria-hidden="true" />
        <span className="tool-activity-card__name">{label}</span>
        <span className="tool-activity-card__line">{toolLine(event.summary)}</span>
        {hint?.path ? <span className="tool-activity-card__path">{hint.path}</span> : null}
        {hint ? <DiffStatLabel hint={hint} /> : <span className="diff-stat is-unavailable" data-diff-stat="unavailable" aria-label="该事件未上报差异统计">无差异统计</span>}
        {running ? <span className="tool-activity-card__live" aria-label="进行中"><i aria-hidden="true" />进行中</span> : null}
        <ChevronRight size={16} className="tool-activity-card__chevron" aria-hidden="true" />
      </button>
      <AnimatePresence initial={false}>
        {open ? (
          <motion.div
            key="tool-detail"
            id={detailId}
            className="tool-activity-card__detail"
            initial={reduce ? false : dialogueMotion.strip.initial}
            animate={dialogueMotion.strip.animate}
            exit={dialogueMotion.strip.exit}
            transition={dialogueTransition('content', reduce)}
          >
            <div className="tool-activity-card__body">{eventLabel(event.kind)} · <InlineMarkdown text={event.summary} /></div>
            <WorkGroupItems event={event} />
          </motion.div>
        ) : null}
      </AnimatePresence>
      <button type="button" className="tool-activity-card__toggle" aria-expanded={open} aria-controls={detailId} onClick={toggle}>{open ? '收起' : '展开'}</button>
    </div>
  )
}

export function TaskTimeline({ events, item, progress, gates = [], connected = true, paused = false, detailState = 'ready' }: {
  readonly events: readonly TaskEventDto[]
  readonly item?: WorkItemDto
  readonly progress?: TaskProgress
  readonly gates?: readonly GateDto[]
  readonly connected?: boolean
  readonly paused?: boolean
  readonly detailState?: 'loading' | 'ready' | 'refreshing' | 'failed' | 'stale'
}) {
  const steps = useMemo(() => visibleEvents(events), [events])
  const history = useHistoryWindow(steps, {
    scope: item?.id ?? '', id: step => step.id, initial: TIMELINE_COLLAPSED, follow: true,
  })
  const summary = progress ? <TaskProgressSummary progress={progress} />
    : item && <TaskProgressStrip item={item} events={events} gates={gates} connected={connected} paused={paused} detailState={detailState} />
  const activity = !summary && steps.findLast(event => isToolEvent(event.kind))
  if (steps.length === 0) {
    return <>{summary}<p className="timeline__empty" role="status" data-task-timeline="empty">还没有执行步骤。</p></>
  }
  return (
    <div className="timeline" data-task-timeline={history.expanded ? 'expanded' : 'collapsed'}>
      {summary}
      {activity && (
        <div className="worker-strip" data-task-worker-strip>
          <Wrench size={16} aria-hidden="true" />
          <span>工作机 {activity.actor.startsWith('wrk_') && <strong>{activity.actor}</strong>} 已领取任务</span>
        </div>
      )}
      <EarlierRows history={history} noun="步骤">
        {!history.expanded && history.count === history.start ? `展开全部 ${steps.length} 条` : undefined}
      </EarlierRows>
      <ol className="timeline__list" start={history.start + 1} aria-label="执行步骤">
        {history.shown.map((event) => {
          if (isToolEvent(event.kind)) {
            return <li key={event.id} className="timeline__step is-tool" data-event-kind={event.kind} data-tone={stepTone(event)}>
              <span className="timeline__kind">{eventLabel(event.kind)}</span>
              <span className="timeline__summary"><ToolActivityCard event={event} /></span>
            </li>
          }
          const actor = actorLabel(event.actor)
          const time = formatClock(event.occurred_at)
          return (
            <li key={event.id} className="timeline__step" data-event-kind={event.kind} data-tone={stepTone(event)}>
              <span className="timeline__kind">{eventLabel(event.kind)}</span>
              <span className="timeline__summary"><InlineMarkdown text={event.summary} /></span>
              {actor ? <span className="timeline__actor">{actor}</span> : null}
              {time ? <time className="timeline__time" dateTime={event.occurred_at}>{time}</time> : null}
            </li>
          )
        })}
      </ol>
      {history.expanded && (
        <button type="button" className="pivot-btn timeline__toggle" aria-expanded onClick={history.reset}>收起</button>
      )}
    </div>
  )
}
