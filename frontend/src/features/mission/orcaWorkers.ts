import { type TaskEventDto, type WorkItemDto, type WorkerNodeDto } from '../../contracts/api'
import { eventLabel, isHeartbeatEvent } from '../../lib/labels'
import { type OrcaWorkerRow, type OrcaWorkerGroup, stamp } from './orcaChatMessages'

/* ── Layer 3: worker chip / roster / sheet ───────────────────────────────── */

/** Orca WorkerDockState words reachable from the kernel's WorkItemState +
 * active_job.job_state. Absent fields never produce a state claim. */
const WORKER_STATE: Readonly<Record<string, string>> = {
  queued: 'starting', working: 'running', waiting: 'needs-you',
  done: 'idle', failed: 'failed', cancelled: 'unexpected',
}

export function orcaWorkerRows(input: {
  readonly item: WorkItemDto
  readonly items?: readonly WorkItemDto[]
  readonly workers?: readonly WorkerNodeDto[]
  /** `GET /user/tasks/{id}` events: `job_leased.actor` is the ledger's real
   * `worker_id`, and its summary is the kernel's worker name. This is the only
   * worker edge the kernel publishes when `active_job` is absent (today's read
   * model); nothing is guessed from progress-event text. */
  readonly events?: readonly TaskEventDto[]
}): readonly OrcaWorkerGroup[] {
  const { item, workers = [], events = [] } = input
  const own: OrcaWorkerRow[] = []
  const job = item.active_job
  if (job) {
    const node = workers.find((w) => w.id === job.worker_id)
    own.push({
      id: job.job_id,
      taskId: item.id,
      name: job.worker_name ?? node?.name ?? job.worker_id ?? job.job_id,
      title: item.goal,
      state: WORKER_STATE[item.state] ?? 'running',
      kind: 'worker',
      changedAt: stamp(job.completed_at ?? job.started_at ?? item.updated_at),
      progressNote: item.latest_result ?? item.next_action ?? null,
      agent: job.executor ?? null,
    })
  } else {
    // Each kernel `job_leased` is one real worker lease for THIS task; dedupe by
    // worker id so a second iteration does not create a second roster identity.
    const seen = new Set<string>()
    for (const event of events) {
      if (event.kind !== 'job_leased' || !event.actor || seen.has(event.actor)) continue
      seen.add(event.actor)
      const node = workers.find((w) => w.id === event.actor)
      own.push({
        id: event.id,
        taskId: item.id,
        name: node?.name ?? event.actor,
        title: item.goal,
        state: WORKER_STATE[item.state] ?? 'running',
        kind: 'worker',
        changedAt: stamp(event.occurred_at),
        progressNote: item.latest_result ?? item.next_action ?? null,
        agent: null,
      })
    }
  }
  const groups: OrcaWorkerGroup[] = []
  if (own.length) groups.push({ label: '工作者', rows: own })
  return groups
}

/* ── Orca's workerDockSummary / workerDockCountText / workerDockChipLabel ────── */
/** `workerDockIsSubagentKind` / `workerDockIsAgentKind` in Orca's
 * worker-dock-labels.ts: provider subagents count apart from workers. Kernel
 * child tasks are the only 'agent' edge; own leases are 'worker'. */
export interface OrcaWorkerSummary {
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
  return { failures, needsYou, running, mixed: kinds.size > 1, total, workers, subagents,
    commands, label: chip, spoken, count: [spoken, status].filter(Boolean).join(' · ') }
}

/** Orca's `workerDockChipLabel`: attention / running / count / empty branches. */
export function workerDockChipLabel(t: WorkerDockTranslator, summary: OrcaWorkerSummary): string {
  if (!summary.total) return ''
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
export function workerDockGlyph(row: OrcaWorkerRow): 'ask' | 'failed' | 'running' | 'queued' | 'done' {
  switch (row.state) {
    case 'needs-you': return 'ask'
    case 'failed': case 'unexpected': return 'failed'
    case 'starting': case 'running': case 'saving': case 'stopping': return 'running'
    case 'waiting': case 'coordinator': case 'unavailable': return 'queued'
    default: return 'done'
  }
}
const GLYPH_TIER: Record<ReturnType<typeof workerDockGlyph>, number> =
  { ask: 0, failed: 1, running: 2, queued: 3, done: 4 }
export function compareWorkerDockCardRows(a: OrcaWorkerRow, b: OrcaWorkerRow): number {
  return GLYPH_TIER[workerDockGlyph(a)] - GLYPH_TIER[workerDockGlyph(b)] ||
    (b.changedAt ?? 0) - (a.changedAt ?? 0) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
}

/** Kept for the chip/roster's own count display; only kernel states count. */
export function orcaWorkerCounts(groups: readonly OrcaWorkerGroup[]): { total: number; running: number } {
  const rows = groups.flatMap((group) => [...group.rows])
  return { total: rows.length, running: rows.filter((row) => row.state === 'running').length }
}

/** Sheet content for one roster row: only the kernel's own task detail. */
export function orcaWorkerDetail(input: {
  readonly row: OrcaWorkerRow
  readonly item: WorkItemDto
  readonly events: readonly TaskEventDto[]
}): readonly string[] {
  const { row, item, events } = input
  const lines = [row.name, row.title]
  if (row.agent) lines.push(row.agent)
  if (item.active_job?.started_at) lines.push(item.active_job.started_at)
  for (const event of events.slice(-12)) {
    if (isHeartbeatEvent(event.kind)) continue
    lines.push([eventLabel(event.kind), event.summary].filter(Boolean).join(' · '))
  }
  return lines
}
