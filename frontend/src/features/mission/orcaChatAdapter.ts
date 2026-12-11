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
/** Orca's conversation scope: `MessageSubmissionDto.task_ref` reaches the
 * kernel as a `MessageDto.blocks[].task_ref` (today `task_id` inside a
 * `task_ref` block) on the USER message. An ASSISTANT reply's `task_ref`
 * blocks are dispatch references (the global conversation's own content),
 * not a binding of that reply to a task conversation. Multica's
 * `messageTaskRef` deliberately treats both as comment bindings; Orca's
 * subagent-scope transcript must not (D2 / C3). */
function orcaMessageTaskRef(message: MessageDto): string | null {
  const candidate = (message as MessageDto & { readonly task_ref?: string | null }).task_ref
  if (typeof candidate === 'string' && candidate) return candidate
  if (message.role !== 'user') return null
  for (const block of message.blocks ?? []) {
    const ref = block.kind === 'task_ref' ? block.task_ref ?? block.task_id : null
    if (typeof ref === 'string' && ref) return ref
  }
  return null
}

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
  /** Elapsed whole seconds Orca's `NativeChatWorkingStatus` takes after settlement. */
  readonly workedSeconds: number | null
  /** Kernel `turn` end status (done/failed/aborted); no lifecycle verdict is invented. */
  readonly status: string | null
}

/** Orca WorkerDockEntry-derived shape; `kind` is which kernel edge proved the row. */
export interface OrcaWorkerRow {
  readonly id: string
  readonly taskId: string
  /** `active_job.worker_name` or the kernel's worker node name; no new identity. */
  readonly name: string
  readonly title: string
  /** Orca WorkerDockState vocabulary, only where WorkItemDto.state / active_job proves it. */
  readonly state: string
  /** Orca's `kind` vocabulary: 'worker' (own lease) / 'agent' (child task). */
  readonly kind: 'worker' | 'agent'
  readonly changedAt: number
  readonly progressNote: string | null
  readonly agent: string | null
  /** One roster row's real kernel conversation: its task detail events/gates/messages,
   * in place of Orca's subagent transcript (no WorkerDockSnapshot/journal exists). */
  readonly transcript?: readonly OrcaChatMessage[]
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
    .filter((message) => orcaMessageTaskRef(message) === null)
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

/** Orca's turn keys come from the user row that opens each turn
 * (`nativeChatRowTurnKeys` / `nativeChatUserRowOpensTurn`); kernel `turn_id` is
 * the host attribution that wins over that positional grouping. */
function nativeChatRowTurnKeys(messages: readonly OrcaChatMessage[]): Map<string, string> {
  const owned = new Map<string, string>()
  let current: string | undefined
  for (const message of messages) {
    if (message.turnId) {
      current = message.turnId
    } else if (message.role === 'user') {
      current = message.id
    }
    if (current) owned.set(message.id, current)
  }
  return owned
}

/** Orca's `selectNativeChatTurnStatuses`: completedByTurn holds settled
 * durations, and only `isWorking` yields `active`. Pivot2 publishes no
 * `durationMs`, so a settled turn's duration is bounded by the kernel's own
 * message timeline — the last `MessageDto.created_at` in that turn — never by
 * `Date.now()` (which would run an old turn's clock for hours). The one SSE
 * settlement the store retains (`lastTurnStatus`) closes the clock at the
 * timestamp the kernel stamped on its final reply. */
export function orcaTurnTimings(state: ConsoleState): readonly OrcaTurnTiming[] {
  const messages = orcaGlobalMessages(state)
  const keys = nativeChatRowTurnKeys(messages)
  const byTurn = new Map<string, { startedAt: number; lastAt: number; status: string | null }>()
  for (const message of messages) {
    const turnId = keys.get(message.id)
    if (!turnId) continue
    const at = message.timestamp
    const entry = byTurn.get(turnId) ?? { startedAt: at, lastAt: at, status: null }
    entry.startedAt = Math.min(entry.startedAt, at)
    entry.lastAt = Math.max(entry.lastAt, at)
    byTurn.set(turnId, entry)
  }
  if (state.activeTurnId) {
    const at = Date.now()
    const entry = byTurn.get(state.activeTurnId) ?? { startedAt: at, lastAt: at, status: null }
    entry.lastAt = Math.max(entry.lastAt, at)
    byTurn.set(state.activeTurnId, entry)
  }
  const settled = state.lastTurnStatus?.turnId ?? null
  return [...byTurn].map(([turnId, entry]) => {
    // Orca's `reduceNativeChatTurnTiming` settles a turn as soon as it stops
    // being the active turn; `selectNativeChatTurnStatuses` then draws
    // `workedFor` for it and `workingFor` only for the live one. Pivot2's
    // kernel stamps both ends on its MessageDto timeline, so the settled
    // duration is bounded by real kernel timestamps (never by Date.now()).
    const working = turnId === state.activeTurnId
    return {
      turnId,
      startedAt: entry.startedAt,
      workedSeconds: working ? null : Math.max(0, Math.floor((entry.lastAt - entry.startedAt) / 1000)),
      status: turnId === settled ? state.lastTurnStatus?.status ?? null : null,
    }
  }).sort((a, b) => a.startedAt - b.startedAt)
}

/** An assistant reply's `task_ref` blocks are the kernel's own dispatch
 * references; they are Orca `NativeChatToolCallBlock`s with the `agent` row
 * word (`subAgentActivity` in `native-chat-tool-icon.ts`) AND Orca's durable
 * `subagentGroup`/`backgroundTask` roster row, which `outlivesTurn` keeps
 * drawn while a settled turn's work folds. No tool block or dispatch is
 * invented: the same `task_id` links the WorkItemDto goal. */
export function orcaDispatchedTasks(state: ConsoleState, turnId: string): readonly OrcaToolCall[] {
  const goals = new Map(state.items.map((item) => [item.id, item.goal]))
  const calls: OrcaToolCall[] = []
  for (const message of state.messages) {
    if (message.turn_id !== turnId || orcaMessageTaskRef(message) !== null) continue
    for (const [index, block] of (message.blocks ?? []).entries()) {
      if (block.kind !== 'task_ref') continue
      const id = block.task_ref ?? block.task_id
      if (typeof id === 'string' && id) calls.push({
        id: `${message.id}:${index}`,
        name: 'agent',
        input: goals.get(id) ?? id,
        state: 'completed',
      })
    }
  }
  return calls
}

/** The turn keys (kernel `turn_id`) whose assistant `task_ref` blocks prove
 * a dispatched roster/task row exists in the global conversation. Orca draws
 * these as `NativeChatSubagentRun` / `NativeChatBackgroundTaskRun` members of
 * the run's standalone rows, which stay outside the settled-turn fold. */
export function orcaDispatchedTurnKeys(state: ConsoleState): ReadonlySet<string> {
  const keys = new Set<string>()
  for (const message of state.messages) {
    if (!message.turn_id || orcaMessageTaskRef(message) !== null) continue
    if ((message.blocks ?? []).some((block) => block.kind === 'task_ref')) keys.add(message.turn_id)
  }
  return keys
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
    // D2 / native-chat-subagent-scope: a task conversation draws only messages
    // the kernel actually addressed to this task (MessageSubmissionDto.task_ref
    // → MessageDto.blocks[].task_ref). An assistant's own `blocks[].task_id`
    // dispatch references are global conversation content, not task messages.
    if (orcaMessageTaskRef(message) !== taskId) continue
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
  const children: OrcaWorkerRow[] = items
    .filter((child) => child.parent_task_id === item.id)
    .map((child) => ({
      id: child.active_job?.job_id ?? child.id,
      taskId: child.id,
      name: child.active_job?.worker_name ?? child.plugin,
      title: child.goal,
      state: WORKER_STATE[child.state] ?? 'running',
      kind: 'agent',
      changedAt: stamp(child.updated_at),
      progressNote: child.latest_result ?? child.next_action ?? null,
      agent: child.active_job?.executor ?? null,
    }))
  const groups: OrcaWorkerGroup[] = []
  if (own.length) groups.push({ label: '工作者', rows: own })
  if (children.length) groups.push({ label: '智能体', rows: children })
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
