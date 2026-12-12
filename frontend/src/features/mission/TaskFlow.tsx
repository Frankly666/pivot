import { useEffect, useMemo, useState } from 'react'
import { ChevronDown, CornerDownRight, GitBranch, Monitor, Workflow } from 'lucide-react'
import type { TaskEventDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import { eventLabel, formatClock } from '../../lib/labels'
import { durationLabel, formatOffset, taskFlow } from './taskFlowModel'

interface Props {
  item: WorkItemDto
  events: readonly TaskEventDto[]
  workers: readonly WorkerNodeDto[]
  items: readonly WorkItemDto[]
  connected: boolean
  onOpenTask?: (item: WorkItemDto) => void
}

const LANE_PALETTE = ['#398ad6', '#00a091', '#9470cd', '#c26e12'] as const

function EventLine({ event }: { event: TaskEventDto }) {
  const label = event.kind === 'job_leased' ? '领取任务' : eventLabel(event.kind)
  const summary = event.summary.replace(/^Worker (.+) 已领取任务$/, '$1').replace(/^(创建任务|产物已登记)\s+/, '')
  return <li className="flow-event" data-event={event.kind}>
    <time dateTime={event.occurred_at}>{formatClock(event.occurred_at)}</time>
    <div>{event.thinking?.trim() ? <details>
      <summary>思考{event.thinking_duration_ms != null && ` · ${durationLabel(event.thinking_duration_ms)}`}</summary>
      <p>{event.thinking}</p>
    </details> : <>
      {event.kind !== 'progress' && <strong>{label}</strong>}
      {summary && summary !== label && <span>{summary}</span>}
      {event.path && <code>{event.path}</code>}
    </>}</div>
  </li>
}

export function TaskFlow({ item, events, workers, items, connected, onOpenTask }: Props) {
  const [now, setNow] = useState(Date.now)
  const [open, setOpen] = useState(false)
  const [focusedLane, setFocusedLane] = useState<string | null>(null)
  const [hoveredTip, setHoveredTip] = useState<string | null>(null)
  const { start, end, leases, entries, live, waitingSegments } = useMemo(
    () => taskFlow(item, events, connected ? now : Date.parse(item.updated_at)),
    [item, events, connected, now],
  )
  useEffect(() => {
    if (!live || !connected) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [live, connected])
  const related = items.filter(other => other.id !== item.id && other.session_id === item.session_id && (
    other.parent_task_id === item.id || other.after_task_id === item.id || other.id === item.parent_task_id || other.id === item.after_task_id))
  const span = Math.max(1000, end - start)
  const percent = (elapsed: number) => `${Math.max(0, Math.min(100, (100 * elapsed) / span))}%`
  const widthPercent = (from: number, to: number) => `${Math.max(1.2, Math.min(100, (100 * (to - from)) / span))}%`
  const latest = entries.findLast(event => event.kind === 'progress' && !event.thinking && event.summary.trim())
  const milestones = entries.filter(event => event.kind !== 'progress' && event.kind !== 'task_created')
  const visibleEntries = focusedLane
    ? entries.filter(event => event.actor === focusedLane || event.kind !== 'progress')
    : entries

  return <section className="task-flow" data-state={item.state} aria-label="执行流程">
    <div className="flow-head">
      <button type="button" className="flow-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="flow-heading">
          <Workflow size={14} aria-hidden="true" />
          <strong>执行流程</strong>
          {entries.length > 0 && <span className="flow-count">{entries.length} 步</span>}
          {leases.length > 0 && <span className="flow-count">{leases.length} 次执行</span>}
        </span>
        <span className="flow-meta">
          <time>{Number.isFinite(end - start) ? durationLabel(end - start) : ''}</time>
          <ChevronDown size={14} aria-hidden="true" className={open ? 'is-open' : undefined} />
        </span>
      </button>
    </div>

    {Number.isFinite(end - start) && (
      <div className="flow-chart" role="img" aria-label={`任务执行时间线，共 ${leases.length} 条节点执行记录`}>
        <div className="flow-lane" data-lane="task" data-dimmed={focusedLane ? 'true' : undefined}>
          <button type="button" className="flow-lane-name" onClick={() => setFocusedLane(null)}>
            <GitBranch size={12} aria-hidden="true" />
            <span>任务主线</span>
          </button>
          <div className="flow-rail">
            <span className="flow-main" />
            {waitingSegments.map((segment, index) => (
              <span
                key={index}
                className="flow-wait"
                style={{ left: percent(segment.from - start), width: widthPercent(segment.from, segment.to) }}
                title={`等待领取 · ${durationLabel(segment.to - segment.from)}`}
              />
            ))}
            {milestones.map(event => {
              const at = Date.parse(event.occurred_at)
              const tip = `${eventLabel(event.kind)} · +${formatOffset(at - start)}`
              return (
                <span
                  key={event.id}
                  className="flow-point"
                  data-kind={event.kind}
                  title={tip}
                  style={{ left: percent(at - start) }}
                  onMouseEnter={() => setHoveredTip(tip)}
                  onMouseLeave={() => setHoveredTip(null)}
                />
              )
            })}
          </div>
        </div>

        {leases.map((lease, laneIndex) => {
          const name = workers.find(worker => worker.id === lease.actor)?.name || '执行节点'
          const color = LANE_PALETTE[laneIndex % LANE_PALETTE.length]!
          const focused = focusedLane === lease.actor
          const dimmed = focusedLane !== null && !focused
          return (
            <div
              className="flow-lane"
              key={lease.id}
              data-focused={focused || undefined}
              data-dimmed={dimmed || undefined}
              style={{ ['--lane-color' as string]: color }}
            >
              <button
                type="button"
                className="flow-lane-name"
                title={`点击筛选 ${name} 的记录`}
                onClick={() => {
                  setFocusedLane(focused ? null : lease.actor)
                  if (!open) setOpen(true)
                }}
              >
                <Monitor size={12} aria-hidden="true" />
                <span>{name}</span>
              </button>
              <div className="flow-rail">
                <span
                  className="flow-branch"
                  style={{ left: percent(lease.start - start) }}
                  aria-hidden="true"
                />
                {lease.steps.map((step, stepIndex) => {
                  const tip = `${name} · ${step.kind === 'long' ? '耗时阶段' : step.kind === 'live' ? '执行中' : '工作段'} ${durationLabel(step.to - step.from)}`
                  return (
                    <span
                      key={stepIndex}
                      className={`flow-seg is-${step.kind}`}
                      style={{ left: percent(step.from - start), width: widthPercent(step.from, step.to) }}
                      title={tip}
                      onMouseEnter={() => setHoveredTip(tip)}
                      onMouseLeave={() => setHoveredTip(null)}
                    />
                  )
                })}
                {lease.ticks.map((tick, tickIndex) => {
                  const tip = `${formatClock(tick.event.occurred_at)} · ${tick.event.summary || '执行进度'}`
                  return (
                    <span
                      key={tickIndex}
                      className="flow-tick"
                      style={{ left: percent(tick.at - start) }}
                      title={tip}
                      onMouseEnter={() => setHoveredTip(tip)}
                      onMouseLeave={() => setHoveredTip(null)}
                    />
                  )
                })}
              </div>
            </div>
          )
        })}

        <div className="flow-scale">
          <span>{formatClock(item.created_at)}</span>
          <span className="flow-tip">{hoveredTip ?? (focusedLane ? '已按节点筛选 · 点任务主线清除' : '点击标题展开步骤明细')}</span>
          <span>{live && connected ? '进行中' : formatClock(new Date(end).toISOString())}</span>
        </div>
      </div>
    )}

    {open && visibleEntries.length > 0 && (
      <ol className="flow-events">
        {visibleEntries.map(event => <EventLine event={event} key={event.id} />)}
      </ol>
    )}
    {!open && item.state === 'working' && latest && <p className="flow-current">{latest.summary}</p>}
    {onOpenTask && related.map(other => <button className="flow-link" key={other.id} type="button" onClick={() => onOpenTask(other)}>
      <CornerDownRight size={14} />{other.id === item.parent_task_id || other.id === item.after_task_id ? '上游' : '后续'}<span>{other.goal}</span>
    </button>)}
  </section>
}
