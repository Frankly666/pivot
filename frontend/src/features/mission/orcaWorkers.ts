import type { TaskEventDto, WorkItemDto, WorkerNodeDto } from '../../contracts/api'
import { type OrcaWorkerRow, type OrcaWorkerGroup, stamp } from './orcaChatMessages'
import { isTaskPhase, statusFact, taskPresentation, type WorkerContext } from './workerPresentation'

/** Only a typed, attributed event makes it onto a node's sheet. Never repeat
 * a conversation, a coordinator decision, a tool payload or reasoning here. */
const records = {
  job_leased: '领取步骤', progress: '上报进展', completed: '提交步骤结果',
  blocked: '上报阻塞', transient_error: '临时错误', terminal_failure: '步骤失败',
  artifact_registered: '登记产物', lease_expired: '领取已过期',
} as const

type Entry = { id: string; label: string; at: string }
export type WorkerReceipt = OrcaWorkerRow & {
  readonly trace?: readonly Entry[]
  readonly attempts?: number
}

const workerKey = (job: string | null, actor: string) => JSON.stringify([job, actor])
function workerTrace(events: readonly TaskEventDto[]) {
  const traces = new Map<string, Entry[]>()
  for (const e of events) {
    if (!e.actor || e.thinking || !Object.hasOwn(records, e.kind) || !stamp(e.occurred_at)) continue
    // Unkeyed legacy receipts prove the actor, not a link to any other event.
    if (!e.job_id && e.kind !== 'job_leased') continue
    const key = workerKey(e.job_id ?? null, e.actor)
    const trace = traces.get(key) ?? []
    traces.set(key, trace)
    trace.push({ id: e.id, label: records[e.kind as keyof typeof records], at: e.occurred_at })
  }
  return traces
}

export function orcaWorkerRows(input: WorkerContext & {
  readonly item: WorkItemDto
  readonly items?: readonly WorkItemDto[]
  readonly workers?: readonly WorkerNodeDto[]
}): readonly OrcaWorkerGroup[] {
  const { item, workers = [], events = [] } = input
  const job = item.active_job
  const rows: WorkerReceipt[] = []
  const seen = new Set<string>()
  const traces = workerTrace(events)
  function append(actor: string, jobId: string | null, at: number, current: boolean) {
    if (seen.has(actor)) return
    seen.add(actor)
    const node = workers.find(w => w.id === actor)
    const id = workerKey(jobId, actor)
    const trace = traces.get(id) ?? []
    const fact = current ? taskPresentation(item, input) : statusFact('recorded')
    const claimed = current && job?.job_state === 'leased'
    const state = claimed || ['sync', 'paused', 'cancelled', 'done', 'failed', 'blocked'].includes(fact.phase)
      ? fact.phase : current && job?.job_state === 'done' ? 'stepDone'
        : current && job?.job_state === 'failed' ? 'stepFailed' : 'recorded'
    rows.push({
      id, taskId: item.id,
      name: (current && job?.worker_name) || node?.name || actor, title: item.goal, kind: 'worker',
      state, changedAt: stamp(trace.at(-1)?.at) || at, progressNote: null,
      agent: current ? job?.executor ?? null : null, trace,
      attempts: current && job && job.attempts > 0 ? job.attempts : undefined,
    })
  }
  // A pending retry can retain the previous worker_id. It is not a lease.
  if (job?.worker_id && job.job_state !== 'pending') {
    append(job.worker_id, job.job_id, stamp(job.completed_at ?? job.started_at), true)
  }
  // Keep prior workers discoverable as records, never as a live headcount.
  for (let i = events.length - 1; i >= 0; i--) {
    const event = events[i]!
    if (event.kind === 'job_leased' && event.actor) {
      append(event.actor, event.job_id ?? null, stamp(event.occurred_at), false)
    }
  }
  return rows.length ? [{ label: '执行节点', rows }] : []
}

/* ── Orca's workerDockSummary / workerDockCountText / workerDockChipLabel ────── */
/** `workerDockIsSubagentKind` / `workerDockIsAgentKind` in Orca's
 * worker-dock-labels.ts: provider subagents count apart from workers. Kernel
 * child tasks are the only 'agent' edge; own leases are 'worker'. */
export interface OrcaWorkerSummary {
  readonly receiptLabel?: string
  readonly failures: number
  readonly needsYou: number
  readonly running: number
  readonly mixed: boolean
  readonly total: number
  readonly workers: number
  readonly subagents: number
  readonly commands: number
  readonly label: string
  readonly spoken: string
  readonly count: string
}

type WorkerDockTranslator = (key: string, fallback: string, options?: Record<string, unknown>) => string

/** Orca's `workerDockCountText` short form (`chip`) and spoken form. */
export function workerDockCountText(
  t: WorkerDockTranslator, workers: number, subagents: number, commands: number,
): { chip: string; spoken: string } {
  if (!workers && !subagents && !commands) return { chip: '', spoken: '' }
  const chipParts: string[] = []
  const spokenParts: string[] = []
  if (workers) {
    const text = t('components.native-chat.workerDock.workerCount', '{{count}} workers', { count: workers, defaultValue_one: '{{count}} worker' })
    chipParts.push(text); spokenParts.push(text)
  }
  if (subagents) {
    const text = t('components.native-chat.workerDock.subagentCount', '{{count}} subagents', { count: subagents, defaultValue_one: '{{count}} subagent' })
    chipParts.push(text); spokenParts.push(text)
  }
  if (commands) {
    const background = t('components.native-chat.workerDock.backgroundCommandCount', '{{count}} background commands', { count: commands, defaultValue_one: '{{count}} background command' })
    spokenParts.push(background)
    chipParts.push(workers || subagents
      ? t('components.native-chat.workerDock.commandCount', '{{count}} commands', { count: commands, defaultValue_one: '{{count}} command' })
      : background)
  }
  const join = (parts: readonly string[], spoken: boolean): string => parts.length === 0 ? '' : parts.reduce((acc, part) =>
    t(spoken ? 'components.native-chat.workerDock.mixedCountSpoken' : 'components.native-chat.workerDock.mixedCount',
      spoken ? '{{workers}}, {{commands}}' : '{{workers}} · {{commands}}', { workers: acc, commands: part }))
  return { chip: join(chipParts, false), spoken: join(spokenParts, true) }
}

/** Orca's `workerDockSummary(identities, rows, t)`. */
export function workerDockSummary(
  t: WorkerDockTranslator, groups: readonly OrcaWorkerGroup[],
): OrcaWorkerSummary {
  const identities = groups.flatMap((group) => [...group.rows])
  let failures = 0, needsYou = 0, running = 0, workers = 0, subagents = 0
  const kinds = new Set<string>()
  for (const row of identities) {
    const kind = row.kind
    kinds.add(kind)
    if (kind === 'agent') subagents++
    else if (kind === 'worker') workers++
    if (row.state === 'failed' || row.state === 'unexpected') failures++
    else if (row.state === 'needs-you') needsYou++
    else if (row.state === 'running' || row.state === 'starting' || row.state === 'stopping') running++
  }
  const total = identities.length
  const commands = total - workers - subagents
  const { chip, spoken } = workerDockCountText(t, workers, subagents, commands)
  const status = failures
    ? t('components.native-chat.workerDock.failedCount', '{{count}} failed', { count: failures })
    : needsYou
      ? t('components.native-chat.workerDock.needsYouCount', '{{count}} needs you', { count: needsYou })
      : running
        ? t('components.native-chat.workerDock.runningCount', '{{count}} running', { count: running })
        : ''
  const latest = identities.find(row => row.state !== 'recorded') ?? identities[0]
  // History is not a concurrent count. Only the projected lease gets a status.
  let receiptLabel: string | undefined
  if (latest && isTaskPhase(latest.state)) {
    const status = statusFact(latest.state).label
    receiptLabel = latest.state === 'recorded' ? '节点记录 · ' + total
      : total > 1 ? status + ' · 另有 ' + (total - 1) + ' 个节点记录' : '执行节点 · ' + status
  }
  return { receiptLabel, failures, needsYou, running, mixed: kinds.size > 1, total, workers, subagents,
    commands, label: chip, spoken, count: [spoken, status].filter(Boolean).join(' · ') }
}

/** Orca's `workerDockChipLabel`: attention / running / count / empty branches. */
export function workerDockChipLabel(t: WorkerDockTranslator, summary: OrcaWorkerSummary): string {
  if (!summary.total) return ''
  if (summary.receiptLabel) return summary.receiptLabel
  if (summary.failures === summary.total) {
    return t('components.native-chat.workerDock.failedCount', '{{count}} failed', { count: summary.failures })
  }
  const singleAgentCategory = !(summary.workers > 0 && summary.subagents > 0)
  const attention = summary.failures + summary.needsYou
  if (attention) {
    const needsYou = t('components.native-chat.workerDock.needsYouCount', '{{count}} needs you', { count: attention })
    return attention === summary.total && !summary.commands && singleAgentCategory
      ? needsYou : [needsYou, summary.label].join(' · ')
  }
  return summary.running && !summary.commands && singleAgentCategory
    ? t('components.native-chat.workerDock.runningCount', '{{count}} running', { count: summary.running })
    : summary.label
}

/** `workerDockGlyph` / `compareWorkerDockCardRows` tiers: ask > failed >
 * running > queued > done; within a tier, most recently changed first. */
export function workerDockGlyph(row: OrcaWorkerRow): 'ask' | 'failed' | 'running' | 'queued' | 'done' | 'history' {
  switch (row.state) {
    case 'blocked': case 'approval': case 'review': case 'clarify': case 'needs-you': return 'ask'
    case 'recorded': case 'cancelled': case 'sync': case 'paused': return 'history'
    case 'claimed': case 'progress': return 'running'
    case 'stepFailed': case 'failed': case 'unexpected': return 'failed'
    case 'starting': case 'running': case 'saving': case 'stopping': return 'running'
    case 'waiting': case 'coordinating': case 'coordinator': case 'unavailable': return 'queued'
    default: return 'done'
  }
}
const GLYPH_TIER: Record<ReturnType<typeof workerDockGlyph>, number> =
  { ask: 0, failed: 1, running: 2, queued: 3, done: 4, history: 5 }
export function compareWorkerDockCardRows(a: OrcaWorkerRow, b: OrcaWorkerRow): number {
  return GLYPH_TIER[workerDockGlyph(a)] - GLYPH_TIER[workerDockGlyph(b)] ||
    (b.changedAt ?? 0) - (a.changedAt ?? 0) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
}

/** Kept for the chip/roster's own count display; only kernel states count. */
export function orcaWorkerCounts(groups: readonly OrcaWorkerGroup[]): { total: number; running: number } {
  const rows = groups.flatMap((group) => [...group.rows])
  return { total: rows.length, running: rows.filter((row) => row.state === 'running').length }
}

/** Legacy text projection follows the same scoped receipts as the sheet. */
export function orcaWorkerDetail({ row, item, events }: {
  readonly row: OrcaWorkerRow
  readonly item: WorkItemDto
  readonly events: readonly TaskEventDto[]
}): readonly string[] {
  if (row.taskId !== item.id) return []
  const trace = workerTrace(events).get(row.id) ?? []
  return [row.name, row.title, ...trace.slice(-12).map(entry => entry.label)]
}
