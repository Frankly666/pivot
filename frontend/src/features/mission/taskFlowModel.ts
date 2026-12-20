import type { GateDto, PluginCatalogDto, TaskEventDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import { eventLabel, isHeartbeatEvent, sortEvents } from '../../lib/labels'
import { activeWorkerCount } from '../../ui/ConsoleTopbar'
import { taskPresentation, type TaskPhase } from './workerPresentation'
import type { DetailState } from './EventEvidence'

export function nodeHint(plugin: PluginCatalogDto, workers: readonly WorkerNodeDto[], now: number) {
  const online = workers.filter(worker => activeWorkerCount([worker], now))
  if (!online.length) return '暂无可用节点'
  const capable = online.filter(worker => worker.labels[`executor:${plugin.executor}`] &&
    (plugin.access === 'readonly' || !worker.labels.readonly_only))
  if (!capable.length) return '在线节点不支持所需执行器或权限'
  const missing = plugin.requires.find(requirement => !capable.some(worker => matches(worker, requirement)))
  if (missing) return `缺少匹配节点 · ${missing === 'os=linux' ? '需要 Linux' : missing}`
  return capable.some(worker => plugin.requires.every(requirement => matches(worker, requirement)))
    ? '等待可用节点领取' : '没有同时满足全部要求的节点'
}

function matches(worker: WorkerNodeDto, requirement: string) {
  const [name, expected] = requirement.split('=')
  const value = worker.labels[name!]
  return expected === undefined ? Boolean(value) : String(value) === expected
}

export function durationLabel(ms: number) {
  if (ms < 1000) return '不足 1 秒'
  const seconds = Math.floor(ms / 1000)
  const minutes = Math.floor(seconds / 60)
  if (minutes >= 60) return `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`
  return minutes ? `${minutes} 分 ${seconds % 60} 秒` : `${seconds} 秒`
}

export function formatOffset(ms: number) {
  const seconds = Math.max(0, Math.round(ms / 1000))
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) {
    const rest = seconds % 60
    return rest ? `${minutes}m${String(rest).padStart(2, '0')}s` : `${minutes}m`
  }
  return `${Math.floor(minutes / 60)}h${String(minutes % 60).padStart(2, '0')}m`
}

export type ProgressState = 'loading' | 'disconnected' | 'unavailable' | 'waiting' | 'running' | 'paused' | 'complete' | 'failed' | 'cancelled'

export interface TaskProgress {
  readonly state: ProgressState
  readonly label: string
  readonly stage: string | null
  readonly action: string | null
  readonly duration: string | null
  readonly liveStart?: number
  readonly liveLease?: string
  readonly node: string | null
  readonly tool: string | null
  readonly result: string | null
  readonly failure: string | null
}

export interface ProgressOptions {
  readonly gates?: readonly GateDto[]
  readonly connected?: boolean
  readonly paused?: boolean
  readonly detailState?: DetailState
  readonly now?: number
}

function progressState(phase: TaskPhase, connected: boolean, detail: DetailState): ProgressState {
  // A read error is not a task verdict. Known verdicts survive a lost connection.
  if (phase === 'done') return 'complete'
  if (phase === 'failed' || phase === 'cancelled') return phase
  if (!connected || detail === 'stale') return 'disconnected'
  if (detail === 'failed') return 'unavailable'
  if (detail === 'loading') return 'loading'
  if (phase === 'paused') return 'paused'
  if (phase === 'claimed' || phase === 'progress') return detail === 'ready' ? 'running' : 'loading'
  return 'waiting'
}

function orderedEvents(events: readonly TaskEventDto[]) {
  return sortEvents(events.filter(event => !isHeartbeatEvent(event.kind) && Number.isFinite(Date.parse(event.occurred_at))))
}

export function taskProgress(item: WorkItemDto, events: readonly TaskEventDto[], options: ProgressOptions = {}) {
  return progressFromOrderedEvents(item, orderedEvents(events), options)
}

/** A preserved delivery can have a later coordination retry in the audit log.
 * It must not paint a completed card as failed or offer a failure branch. */
export function supersededEvent(item: WorkItemDto, event: TaskEventDto) {
  return item.state === 'done' && event.kind === 'coordination_failed' && event.superseded === true
}

/** The flow and its summary share one ordered ledger. A job may be a historical
 * projection, and retries can reuse both its id and the previous worker id. */
export function progressFromOrderedEvents(item: WorkItemDto, ordered: readonly TaskEventDto[], {
  gates = [], connected = true, paused = false, detailState = 'ready', now,
}: ProgressOptions): TaskProgress {
  const presentation = taskPresentation(item, { gates, events: ordered, connected, paused })
  const phase = presentation.phase
  const state = progressState(phase, connected, detailState)
  const progress: TaskProgress = {
    state, label: presentation.label, stage: null, action: null, node: null,
    duration: null, tool: null, result: null, failure: null,
  }
  if (state === 'loading') return { ...progress, label: detailState === 'refreshing' ? '正在更新' : '正在读取' }
  if (state === 'unavailable') return { ...progress, label: '记录读取失败' }
  if (state === 'disconnected') return { ...progress, label: connected ? '记录待同步' : '已断线' }
  if (state === 'paused') return progress
  if (state === 'waiting') {
    const gate = gates.find(g => g.kind === phase && g.state === 'open' && g.task_id === item.id && g.session_id === item.session_id)
    const prompt = gate?.payload.question ?? gate?.payload.headline
    const fallback: Partial<Record<TaskPhase, string>> = {
      approval: '等待审批决定', clarify: '等待你的回答', review: '等待验收决定',
      blocked: '等待解除阻塞', dependency: '等待前序任务完成', planning: '等待规划',
      queue: '等待节点领取', pending: '等待节点领取', retry: '等待重试',
      waiting: '等待处理', coordinating: '等待协调',
    }
    const phaseFallback = fallback[phase] || null
    const nextAction = item.next_action?.trim() || null
    // Queue, pending and retry describe scheduler ownership. Keep that
    // contract visible even when a stale next_action still says to read output.
    const action = (typeof prompt === 'string' && prompt.trim()) || item.blocker?.trim() ||
      (phase === 'queue' || phase === 'pending' || phase === 'retry' ? phaseFallback : nextAction || phaseFallback)
    return { ...progress, action: action && (action !== progress.label || ['queue', 'pending', 'retry'].includes(phase)) ? action : null,
      stage: gate && item.phase === 'dependency' ? '等待前序' : null }
  }
  const job = item.active_job
  const node = job?.worker_name || job?.worker_id || null
  const firstStart = job?.started_at ? Date.parse(job.started_at) : NaN
  if (state !== 'running' || !job) {
    const finished = job?.completed_at ? Date.parse(job.completed_at) : NaN
    return {
      ...progress,
      duration: finished >= firstStart ? formatOffset(finished - firstStart) : null,
      node: job && ['done', 'failed', 'dead'].includes(job.job_state) ? node : null,
      result: state === 'complete' ? item.latest_result?.trim() || item.progress_summary?.trim() || null : null,
      failure: state === 'failed' ? item.blocker?.trim() || item.latest_result?.trim() || null : null,
      action: state === 'cancelled' ? item.blocker?.trim() || null : null,
    }
  }

  const lease = ordered.findLast(event => event.job_id === job.job_id && event.kind === 'job_leased')
  const current = job.attempts <= 1 || ordered.filter(e => e.job_id === job.job_id && e.kind === 'job_leased').length >= job.attempts
  const start = lease && current ? Date.parse(lease.occurred_at) : job.attempts <= 1 ? firstStart : NaN
  const receipt = current && ordered.findLast(e => e.job_id === job.job_id && (releases.has(e.kind) || e.kind === 'job_leased'))
  if (receipt && (receipt !== lease || receipt.actor !== job.worker_id)) {
    return { ...progress, state: 'waiting', label: '等待同步' }
  }
  // Legacy windows may omit job ids. Never borrow a different branch's tool
  // or reasoning text, or report an earlier attempt as the current action.
  const legacy = job.attempts <= 1 && !ordered.some(e => e.job_id)
  const latest = current && ordered.findLast(e => e.kind === 'progress' && !e.thinking && e.actor === job.worker_id &&
    (e.job_id === job.job_id || legacy) && Date.parse(e.occurred_at) >= start)
  const tool = latest && (latest.equipment?.find(ref => ref.kind === 'tool')?.slug || (latest.tool_args ? '工具调用' : null))
  const end = now ?? Date.now()
  return {
    ...progress, node, tool: tool || null, stage: latest ? eventLabel(latest.kind) : null,
    action: (latest && !legacy && latest.summary.trim()) || item.progress_summary?.trim() || item.next_action?.trim() || (latest && latest.summary.trim()) || null,
    duration: end >= start ? formatOffset(end - start) : null,
    liveStart: now == null && end >= start ? start : undefined,
    liveLease: current ? lease?.id : undefined,
  }
}

const releases = new Set(['probe_blocked', 'probe_corrected', 'completed', 'terminal_failure', 'task_cancelled', 'transient_error', 'lease_expired', 'blocked'])
export const alerts = new Set(['watchdog_alert', 'watchdog_blocked', 'probe_blocked'])
export function abnormal(kind: string) {
  return alerts.has(kind) || ['terminal_failure', 'transient_error', 'lease_expired', 'blocked', 'event_rejected', 'gate_reject'].includes(kind)
}
export interface FlowLease {
  id: string
  actor: string
  job?: string | null
  slot: number
  index: number
  start: number
  end?: number
  release?: string
  running: boolean
}

/** Only explicit leases create branches. Ambiguous unkeyed events stay on the trunk. */
export function taskFlow(item: WorkItemDto, events: readonly TaskEventDto[], now: number) {
  const sorted = orderedEvents(events)
  const entries = sorted.filter((e, i) => {
    const next = sorted[i + 1]
    return e.kind !== 'progress' || e.thinking?.trim() || e.path?.trim() || e.tool_args || e.equipment?.length ||
      Number.isFinite(e.additions) || Number.isFinite(e.deletions) ||
      (e.summary.trim() && !(next?.kind === 'completed' && next.actor === e.actor && next.job_id === e.job_id && next.summary.trim() === e.summary.trim()))
  })
  const live = item.state === 'working' || item.state === 'queued'
  const active = new Set<FlowLease>()
  const leases: FlowLease[] = []
  const rows = entries.map(event => {
    const time = Date.parse(event.occurred_at)
    const matches = [...active].filter(l => event.job_id ? l.job === event.job_id : l.actor === event.actor)
    let lane: FlowLease | undefined = matches.length === 1 ? matches[0] : undefined
    if (event.kind === 'job_leased') {
      let slot = 1
      while ([...active].some(l => l.slot === slot)) slot++
      lane = { id: event.id, actor: event.actor, job: event.job_id, index: leases.length, slot, start: time, running: live }
      leases.push(lane)
      active.add(lane)
    }
    const tracks = [...active]
    if (releases.has(event.kind)) {
      if (!event.job_id && active.size === 1 && event.kind !== 'completed') lane ??= tracks[0]
      for (const l of event.kind === 'task_cancelled' ? tracks : lane ? [lane] : []) {
        l.end = time
        l.release = event.id
        l.running = false
        active.delete(l)
      }
    }
    return { event, lane, tracks }
  })
  const last = entries.at(-1)
  const end = Math.max(Date.parse(item.updated_at) || 0, last ? Date.parse(last.occurred_at) : 0, live ? now : 0)
  return { ordered: sorted, entries, rows, leases, end, live: live && active.size > 0 }
}
