import type { PluginCatalogDto, TaskEventDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import { isHeartbeatEvent } from '../../lib/labels'
import { activeWorkerCount } from '../../ui/ConsoleTopbar'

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
  const sorted = events.filter(e => !isHeartbeatEvent(e.kind) && Number.isFinite(Date.parse(e.occurred_at)))
    .sort((a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at))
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
  return { entries, rows, leases, end, live: live && active.size > 0 }
}
