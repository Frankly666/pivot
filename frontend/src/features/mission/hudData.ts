/* HY4 · Read-only projection from kernel DTOs to the HUD views.
 *
 * Everything here derives from real kernel fields already carried by the
 * frontend (MessageDto, WorkItemDto, TaskEventDto, GateDto): no fixtures, no
 * fabricated branches, no guessed anchors. Fields only the Kernel Implementer's
 * P0 read model will emit are declared optional on WorkItemDto; when absent the
 * corresponding display simply has nothing to show.
 *
 * Donor display seams:
 *   packages/views/workflows/timeline-handoff.tsx   (handed-to / brief row)
 *   packages/ui/components/ui/stepper.tsx          (vertical spine/separator)
 *   packages/views/issues/components/sub-issues-agent-working-chip.tsx (+N fold)
 *   packages/views/issues/components/process-activity-block.tsx (fold summary)
 *   packages/views/issues/components/deliverables/deliverables-section.tsx
 */
import type { ArtifactDto, GateDto, MessageDto, TaskEventDto, WorkItemDto } from '../../contracts/api'
import { kernelStateLabel } from './activityFeedAdapter'

/* ── conversation turns ── */

/** One conversation turn = the exact `turn_id` of the kernel messages. */
export interface HudTurn {
  readonly turnId: string
  readonly createdAt: string
  readonly messages: readonly MessageDto[]
}

/** Messages with task_ref: null are the global conversation's trunk; a task
 *  conversation uses messages bound to that task. `messageTaskRef` stays in the
 *  adapter so both paths use the same task_ref / blocks.task_id rule. */
export function buildTurns(messages: readonly MessageDto[]): readonly HudTurn[] {
  const turns: HudTurn[] = []
  const byId = new Map<string, number>()
  for (const message of messages) {
    const id = message.turn_id ?? message.client_message_id
    const at = byId.get(id)
    if (at === undefined) {
      byId.set(id, turns.length)
      turns.push({ turnId: id, createdAt: message.created_at, messages: [message] })
    } else {
      const turn = turns[at]
      turns[at] = { ...turn, messages: [...turn.messages, message] }
    }
  }
  return turns.sort((a, b) => a.createdAt.localeCompare(b.createdAt))
}

/* ── dispatch branches ── */

/** A Worker dispatch branch is a child task anchored by its OWN
 *  `created_by_turn` (ledger Task.created_by_turn → TaskView → WorkItemDto).
 *  No created_by_turn ⇒ no anchor, no guessing from timestamps or ordering. */
export interface HudDispatch {
  readonly task: WorkItemDto
  readonly turnId: string
  readonly label: string
  readonly status: string
  readonly failed: boolean
  /** Elapsed milliseconds from real job timestamps, or null when unavailable. */
  readonly durationMs: number | null
  readonly startedAt: string | null
  readonly completedAt: string | null
}

/** `active_job` / worker P0 fields, preferred over the task state for the
 *  branch's identity; falls back to reads already present on WorkItemDto. */
export function dispatchIdentity(task: WorkItemDto): string {
  const job = task.active_job
  return job?.worker_name || job?.executor || workerNameFrom(task) || task.plugin
}

function workerNameFrom(task: WorkItemDto): string | null {
  const extra = task as { readonly worker_name?: string | null; readonly executor?: string | null }
  return extra.worker_name || extra.executor || null
}

/** Prefer the job's own timestamps (started_at / completed_at); a finished
 *  running job is elapsed-so-far. Never invent a duration from unrelated rows. */
function durationOf(task: WorkItemDto, now: number): { readonly ms: number | null; readonly startedAt: string | null; readonly completedAt: string | null } {
  const job = task.active_job
  const startedAt = job?.started_at ?? null
  const completedAt = job?.completed_at ?? null
  const start = startedAt ? new Date(startedAt).getTime() : NaN
  if (!Number.isFinite(start)) return { ms: null, startedAt, completedAt }
  const end = completedAt ? new Date(completedAt).getTime() : null
  const stop = end !== null && Number.isFinite(end) ? end : now
  const ms = stop >= start ? stop - start : null
  return { ms, startedAt, completedAt }
}

export function buildDispatches(tasks: readonly WorkItemDto[], parentId: string | null, now: number): readonly HudDispatch[] {
  return tasks
    .filter((task) => task.parent_task_id === parentId && typeof task.created_by_turn === 'string' && task.created_by_turn.length > 0)
    .map((task) => {
      const { ms, startedAt, completedAt } = durationOf(task, now)
      return {
        task,
        turnId: task.created_by_turn as string,
        label: task.goal,
        status: kernelStateLabel(task.state),
        failed: task.state === 'failed',
        durationMs: ms,
        startedAt,
        completedAt,
      }
    })
    .sort((a, b) => (a.startedAt ?? a.task.created_at).localeCompare(b.startedAt ?? b.task.created_at))
}

/** Turns with their real anchored branches; more than MAX_PARALLEL folds to +N. */
export const MAX_PARALLEL_BRANCHES = 2
export interface HudTimelineNode {
  readonly turn: HudTurn
  readonly dispatches: readonly HudDispatch[]
  readonly foldedCount: number
}

export function buildTimelineNodes(turns: readonly HudTurn[], dispatches: readonly HudDispatch[]): readonly HudTimelineNode[] {
  return turns.map((turn) => {
    const own = dispatches.filter((dispatch) => dispatch.turnId === turn.turnId)
    return {
      turn,
      dispatches: own.slice(0, MAX_PARALLEL_BRANCHES),
      foldedCount: Math.max(0, own.length - MAX_PARALLEL_BRANCHES),
    }
  })
}

export type HudTimelineFilter = 'all' | 'handoffs' | 'failed'
/** counts come from the same anchored branches, never from a mock list. */
export function timelineFilterCounts(nodes: readonly HudTimelineNode[]): Readonly<Record<HudTimelineFilter, number>> {
  let handoffs = 0
  let failed = 0
  for (const node of nodes) {
    handoffs += node.dispatches.length + node.foldedCount
    failed += node.dispatches.filter((dispatch) => dispatch.failed).length
  }
  return { all: handoffs, handoffs, failed }
}

export function matchesTimelineFilter(dispatch: HudDispatch, filter: HudTimelineFilter): boolean {
  return filter !== 'failed' || dispatch.failed
}

/** Compact elapsed capsule, e.g. `2 分钟` / `4 分钟` in the reference structure. */
export function formatDuration(ms: number | null): string | null {
  if (ms === null || !Number.isFinite(ms) || ms < 0) return null
  const seconds = Math.floor(ms / 1000)
  if (seconds < 60) return `${seconds} 秒`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} 分钟`
  const hours = Math.floor(minutes / 60)
  return `${hours} 小时`
}

/* ── conversation process fold ── */

/** One summary line like 「2 次编辑 · 1 条命令 +42 −2」, all counts from real
 *  event kinds / event.detail fields. Returns null when there is nothing to say. */
export interface HudProcessSummary {
  readonly edits: number
  readonly commands: number
  readonly additions: number | null
  readonly deletions: number | null
  readonly parts: readonly string[]
  readonly text: string
  readonly events: readonly TaskEventDto[]
}

const EDIT_KIND = /edit|write|patch|code_committed/i
const COMMAND_KIND = /command|exec|shell|bash|tool_use|tool_call/i

export function processSummary(events: readonly TaskEventDto[]): HudProcessSummary | null {
  const rows = events.filter((event) => !/heartbeat/i.test(event.kind))
  if (rows.length === 0) return null
  let edits = 0
  let commands = 0
  let additions: number | null = null
  let deletions: number | null = null
  for (const event of rows) {
    if (EDIT_KIND.test(event.kind) || event.additions != null || event.deletions != null || event.path != null) edits += 1
    if (COMMAND_KIND.test(event.kind)) commands += 1
    if (typeof event.additions === 'number' && Number.isFinite(event.additions)) additions = (additions ?? 0) + event.additions
    if (typeof event.deletions === 'number' && Number.isFinite(event.deletions)) deletions = (deletions ?? 0) + event.deletions
  }
  if (edits === 0 && commands === 0 && additions === null && deletions === null) return null
  const parts: string[] = []
  if (edits > 0) parts.push(`${edits} 次编辑`)
  if (commands > 0) parts.push(`${commands} 条命令`)
  const diff = additions !== null && deletions !== null ? `+${additions} −${deletions}` : null
  // The reference line reads 「2 次编辑 · 1 条命令 +42 −2」: counts joined with ·,
  // the DiffStat appended with a space so it stays its own visual group.
  const text = `${parts.join(' · ')}${diff ? ` ${diff}` : ''}`
  return { edits, commands, additions, deletions, parts, text, events: rows }
}

/* ── deliverables ── */

/** DeliverablesSection renders nothing until a file exists; here the file list
 *  is exactly WorkItemDto.artifacts (plus optional child artifacts, still real
 *  kernel artifacts). No placeholder / demo entries. */
export function collectArtifacts(item: WorkItemDto, tasks: readonly WorkItemDto[] = []): readonly { readonly task: WorkItemDto; readonly artifact: ArtifactDto }[] {
  const scope = [item, ...tasks.filter((task) => task.parent_task_id === item.id)]
  return scope.flatMap((task) => task.artifacts.map((artifact) => ({ task, artifact })))
}

/** Task-level clarify gate binding (P0): the kernel now binds a clarify gate
 *  from a task_ref message to that task, so the real GateDto.task_id is the
 *  only source; no extra task field is needed. */
export function clarifyGateFor(item: WorkItemDto, gates: readonly GateDto[]): GateDto | null {
  return gates.find((gate) => gate.kind === 'clarify' && gate.state === 'open' && gate.task_id === item.id) ?? null
}

/** Whether the frontend has actually received the P0 fields in this snapshot. */
export function hudFieldAvailability(tasks: readonly WorkItemDto[]): { readonly createdByTurn: boolean; readonly activeJob: boolean; readonly clarifyGate: boolean } {
  return {
    createdByTurn: tasks.some((task) => 'created_by_turn' in task),
    activeJob: tasks.some((task) => 'active_job' in task),
    clarifyGate: true, // GateDto.task_id (already in the contract), bound by turn_commit.py P0
  }
}
