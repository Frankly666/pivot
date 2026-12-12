import type { PluginCatalogDto, TaskEventDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import { isHeartbeatEvent } from '../../lib/labels'
import { activeWorkerCount } from '../../ui/ConsoleTopbar'

export interface FlowStep {
  readonly from: number
  readonly to: number
  readonly kind: 'work' | 'long' | 'live'
}

export interface FlowLease {
  readonly id: string
  readonly actor: string
  readonly start: number
  end: number
  readonly ticks: readonly { readonly at: number; readonly event: TaskEventDto }[]
  readonly steps: readonly FlowStep[]
  readonly running: boolean
}

const LONG_STEP_MS = 15_000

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

const releases = new Set(['completed', 'terminal_failure', 'task_cancelled', 'transient_error', 'lease_expired', 'blocked'])

export function taskFlow(item: WorkItemDto, events: readonly TaskEventDto[], now: number) {
  const ordered = events.filter(event => !isHeartbeatEvent(event.kind) && Number.isFinite(Date.parse(event.occurred_at)))
    .sort((left, right) => Date.parse(left.occurred_at) - Date.parse(right.occurred_at))
  const first = ordered[0]
  const last = ordered.at(-1)
  const created = Date.parse(item.created_at)
  const start = first ? Math.min(Date.parse(first.occurred_at), Number.isFinite(created) ? created : Infinity) : created
  const live = item.state === 'working' || item.state === 'queued'
  const end = Math.max(start, last ? Date.parse(last.occurred_at) : start, live ? now : Date.parse(item.updated_at) || start)
  const rawLeases: {
    id: string
    actor: string
    start: number
    end: number
    ticks: { at: number; event: TaskEventDto }[]
    closed: boolean
  }[] = []
  let lease: typeof rawLeases[number] | undefined
  for (const event of ordered) {
    const time = Date.parse(event.occurred_at)
    if (event.kind === 'job_leased') {
      if (lease) {
        lease.end = time
        lease.closed = true
      }
      lease = { id: event.id, actor: event.actor, start: time, end, ticks: [], closed: false }
      rawLeases.push(lease)
    } else if (lease && releases.has(event.kind)) {
      lease.end = time
      lease.closed = true
      lease = undefined
    } else if (lease && event.kind === 'progress' && event.actor === lease.actor) {
      lease.ticks.push({ at: time, event })
    }
  }
  const leases: FlowLease[] = rawLeases.map(raw => {
    const running = !raw.closed && live
    const steps: FlowStep[] = []
    let previous = raw.start
    for (const tick of raw.ticks) {
      if (tick.at > previous) {
        steps.push({ from: previous, to: tick.at, kind: tick.at - previous >= LONG_STEP_MS ? 'long' : 'work' })
        previous = tick.at
      }
    }
    if (raw.end > previous) {
      steps.push({
        from: previous,
        to: raw.end,
        kind: running ? 'live' : raw.end - previous >= LONG_STEP_MS ? 'long' : 'work',
      })
    }
    return {
      id: raw.id,
      actor: raw.actor,
      start: raw.start,
      end: raw.end,
      ticks: raw.ticks,
      steps,
      running,
    }
  })
  const entries = ordered.filter((event, index) => {
    const next = ordered[index + 1]
    return event.kind !== 'progress' || Boolean(event.thinking || event.path) ||
      Boolean(event.summary.trim() && !(next?.kind === 'completed' && next.summary.trim() === event.summary.trim()))
  })
  const waitingSegments: readonly { readonly from: number; readonly to: number }[] = leases.length
    ? leases[0]!.start > start + 500
      ? [{ from: start, to: leases[0]!.start }]
      : []
    : item.state === 'queued'
      ? [{ from: start, to: end }]
      : []
  return { start, end, leases, entries, live, waitingSegments }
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
