/* P0 dialog-orca · Pivot2 kernel events → Orca native-chat data contract.
 *
 * EXPLORE.md §3「部分能抄」/§4.2: Orca's components eat `NativeChatMessage[]`,
 * `NativeChatBlock[]`, turn timing and worker-dock rows. This file is ONLY a
 * projection of what the Pivot2 kernel already publishes: SnapshotDto, the 6
 * SSE kinds, MessageDto, WorkItemDto.active_job, TaskEventDto, GateDto,
 * WorkerNodeDto. No Orca host RPC, no journal submissions, no invented fields.
 *
 * Orca sources: shared/native-chat/native-chat-types.ts:102-359 (NativeChatMessage
 * / NativeChatBlock / NativeChatToolCallBlock), shared/native-chat/transcript/
 * turns/native-chat-turn-status.ts, shared/native-chat/tools/native-chat-tool-icon.ts
 * (category by row word), shared/orchestration/dock/worker-dock.ts (row shape).
 */
import type {
  GateDto, MessageDto, TaskEventDto, WorkItemDto, WorkerNodeDto,
} from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import { eventLabel, isHeartbeatEvent } from '../../lib/labels'
import { messageTaskRef } from './activityFeedAdapter'

/** The subset of Orca's NativeChatMessage we can fill from kernel data. */
export interface OrcaChatMessage {
  readonly id: string
  readonly role: 'user' | 'assistant' | 'reasoning' | 'tool'
  readonly text: string
  readonly timestamp: number
  readonly turnId: string | null
  readonly state?: 'completed'
  readonly completedAt?: number
  /** Orca NativeChatToolCallBlock[] for this row (kernel tool-ish events only). */
  readonly tools: readonly OrcaToolCall[]
}

export interface OrcaToolCall {
  readonly id: string
  readonly name: string
  readonly input: string
  readonly state: 'completed' | 'failed'
}

export interface OrcaTurnTiming {
  readonly turnId: string
  readonly startedAt: number
  readonly endedAt: number | null
  /** Kernel `turn` end status (done/failed/aborted); no lifecycle verdict is invented. */
  readonly status: string | null
}

export interface OrcaWorkerRow {
  readonly id: string
  readonly taskId: string
  /** `active_job.worker_name` or the kernel's worker node name; no new identity. */
  readonly name: string
  readonly title: string
  /** Orca WorkerDockState vocabulary, only where WorkItemDto.state / active_job proves it. */
  readonly state: string
  readonly changedAt: number
  readonly progressNote: string | null
  readonly agent: string | null
}

export interface OrcaWorkerGroup {
  readonly label: string
  readonly rows: readonly OrcaWorkerRow[]
}

const stamp = (iso: string | null | undefined): number => {
  const value = iso ? new Date(iso).getTime() : NaN
  return Number.isFinite(value) ? value : 0
}

/** Orca's `nativeChatToolCategory` reads the rendered row word. Only kernel kinds
 * with a real Orca category word are tool calls; the rest stay text rows. */
const TOOL_NAME_BY_KIND: Readonly<Record<string, string>> = {
  // `read` / `exec` / `diff` are Orca's own category words (native-chat-tool-icon.ts:59-96).
  // Kernel `progress` events carry `path` only for file reads (`读取 X` / `查找 X 下文件`),
  // so they become Orca read-run members; command-shaped progress stays a text row.
  artifact_registered: 'read',
  turn_recorded: 'exec',
}

/** Orca's category words for a kernel event; `null` = no tool-call claim. */
function toolCallOf(event: TaskEventDto): OrcaToolCall | null {
  const name = TOOL_NAME_BY_KIND[event.kind]
    ?? (event.kind === 'progress' && event.path ? 'read' : null)
  if (!name) return null
  return {
    id: event.id,
    name,
    input: event.path ?? event.summary,
    state: /failed|rejected|expired|cancel/i.test(event.kind) ? 'failed' : 'completed',
  }
}

/* ── Layer 1: global Super Agent conversation ─────────────────────────────── */

/** `ConsoleState.messages` (task_ref === null) → Orca message rows, in kernel
 * order. No journal position exists, so `created_at` is the only sort key. */
export function orcaGlobalMessages(state: ConsoleState): readonly OrcaChatMessage[] {
  const rows = state.messages
    .filter((message) => messageTaskRef(message) === null)
    .map((message) => ({
      id: message.id,
      role: message.role === 'user' ? ('user' as const) : ('assistant' as const),
      text: message.text,
      timestamp: stamp(message.created_at),
      turnId: message.turn_id,
      state: message.status === 'done' || message.status === 'failed' || message.status === 'aborted'
        ? ('completed' as const) : undefined,
      tools: [] as readonly OrcaToolCall[],
    }))
  return [...rows].sort((a, b) => a.timestamp - b.timestamp || a.id.localeCompare(b.id))
}

/** Turn clock from SSE `turn` start/end + `MessageDto.created_at`. Orca's
 * `describeNativeChatTurnStatus` takes startedAt / workedSeconds; no persisted
 * `durationMs` / `outcome` exists in the kernel, so those are omitted. */
export function orcaTurnTimings(state: ConsoleState): readonly OrcaTurnTiming[] {
  const byTurn = new Map<string, { startedAt: number; endedAt: number | null; status: string | null }>()
  for (const message of state.messages) {
    if (!message.turn_id) continue
    const at = stamp(message.created_at)
    const entry = byTurn.get(message.turn_id) ?? { startedAt: at, endedAt: null, status: null }
    entry.startedAt = Math.min(entry.startedAt || at, at)
    // The `turn` SSE settlement closes the clock (see state.lastTurnStatus
    // below); a turn with no published end keeps no duration (native-chat.mdx:138).
    byTurn.set(message.turn_id, entry)
  }
  if (state.activeTurnId) {
    const at = Date.now()
    const entry = byTurn.get(state.activeTurnId) ?? { startedAt: at, endedAt: null, status: null }
    entry.startedAt = entry.startedAt || at
    byTurn.set(state.activeTurnId, entry)
  }
  if (state.lastTurnStatus) {
    const entry = byTurn.get(state.lastTurnStatus.turnId)
    if (entry) {
      entry.status = state.lastTurnStatus.status
      if (entry.endedAt === null) entry.endedAt = Date.now()
    }
  }
  return [...byTurn].map(([turnId, entry]) => ({
    turnId,
    startedAt: entry.startedAt,
    // A turn whose end the kernel did not publish keeps no duration (native-chat.mdx:138).
    endedAt: entry.status !== null ? entry.endedAt : null,
    status: entry.status,
  })).sort((a, b) => a.startedAt - b.startedAt)
}

/** Kernel `task` SSE items dispatched by a turn become tool-run members of that
 * turn (`runAgent_other` in Orca's vocabulary). No invented tool protocol. */
export function orcaDispatchedTasks(state: ConsoleState, turnId: string): readonly WorkItemDto[] {
  return state.items.filter((item) => item.created_by_turn === turnId)
}

/* ── Layer 2: one task's own conversation ────────────────────────────────── */

/** `GET /user/tasks/{id}` events/gates + task-bound messages → Orca rows.
 * Heartbeats dropped at the adapter seam (same rule as feedKernelActivity). */
export function orcaTaskMessages(input: {
  readonly item: WorkItemDto
  readonly events: readonly TaskEventDto[]
  readonly gates?: readonly GateDto[]
  readonly messages?: readonly MessageDto[]
}): readonly OrcaChatMessage[] {
  const rows: OrcaChatMessage[] = []
  const taskId = input.item.id
  for (const event of input.events) {
    if (isHeartbeatEvent(event.kind)) continue
    const at = stamp(event.occurred_at)
    const tools = toolCallOf(event)
    rows.push({
      id: event.id,
      role: tools ? 'tool' : 'assistant',
      text: tools ? '' : [eventLabel(event.kind), event.summary].filter(Boolean).join(' · '),
      timestamp: at,
      turnId: null,
      state: 'completed',
      tools: tools ? [tools] : [],
    })
  }
  for (const gate of input.gates ?? []) {
    if (gate.task_id !== taskId || gate.state !== 'open') continue
    rows.push({
      id: `gate:${gate.id}`,
      role: 'assistant',
      text: gate.kind === 'approval' ? '待批准' : gate.kind === 'clarify' ? '等你回答' : '待验收',
      timestamp: stamp(gate.created_at),
      turnId: null,
      state: 'completed',
      tools: [],
    })
  }
  for (const message of input.messages ?? []) {
    if (messageTaskRef(message) !== taskId) continue
    rows.push({
      id: message.id,
      role: message.role === 'user' ? 'user' : 'assistant',
      text: message.text,
      timestamp: stamp(message.created_at),
      turnId: message.turn_id,
      state: message.status === 'done' || message.status === 'failed' || message.status === 'aborted'
        ? 'completed' : undefined,
      tools: [],
    })
  }
  return rows.sort((a, b) => a.timestamp - b.timestamp || a.id.localeCompare(b.id))
}

/* ── Layer 3: worker chip / roster / sheet ───────────────────────────────── */

/** Orca WorkerDockState words reachable from the kernel's WorkItemState +
 * active_job.job_state. Absent fields never produce a state claim. */
const WORKER_STATE: Readonly<Record<string, string>> = {
  queued: 'starting', working: 'running', waiting: 'needs-you',
  done: 'idle', failed: 'failed', cancelled: 'unexpected',
}

/** One task's own workers (active_job) and its child tasks (parent_task_id):
 * `hudData.ts:109-126` uses exactly these kernel edges. */
export function orcaWorkerRows(input: {
  readonly item: WorkItemDto
  readonly items: readonly WorkItemDto[]
  readonly workers?: readonly WorkerNodeDto[]
  /** `GET /user/tasks/{id}` events: `job_leased.actor` is the ledger's real
   * `worker_id`, and its summary is the kernel's worker name. This is the only
   * worker edge the kernel publishes when `active_job` is absent (today's read
   * model); nothing is guessed from progress-event text. */
  readonly events?: readonly TaskEventDto[]
}): readonly OrcaWorkerGroup[] {
  const { item, items, workers = [], events = [] } = input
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
        changedAt: stamp(event.occurred_at),
        progressNote: item.latest_result ?? item.next_action ?? null,
        agent: null,
      })
    }
  }
  const children: OrcaWorkerRow[] = items
    .filter((child) => child.parent_task_id === item.id)
    .map((child) => ({
      id: child.active_job?.job_id ?? child.id,
      taskId: child.id,
      name: child.active_job?.worker_name ?? child.plugin,
      title: child.goal,
      state: WORKER_STATE[child.state] ?? 'running',
      changedAt: stamp(child.updated_at),
      progressNote: child.latest_result ?? child.next_action ?? null,
      agent: child.active_job?.executor ?? null,
    }))
  const groups: OrcaWorkerGroup[] = []
  if (own.length) groups.push({ label: '工作者', rows: own })
  if (children.length) groups.push({ label: '智能体', rows: children })
  return groups
}

/** The chip's count copy is Orca's `workerDock.runningCount` (「{{count}} 个运行中」),
 * counted only over rows whose kernel state really says running. */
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
