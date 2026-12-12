/* P0 dialog-orca · Pivot2 kernel events → Orca native-chat data contract.
 *
 * EXPLORE.md §3「部分能抄」/§4.2: Orca's components eat `NativeChatMessage[]`,
 * `NativeChatBlock[]`, turn timing and worker-dock rows. This file is ONLY a
 * projection of what the Pivot2 kernel already publishes: SnapshotDto, the 6
 * SSE kinds, MessageDto, WorkItemDto.active_job, TaskEventDto, GateDto,
 * WorkerNodeDto, plus the kernel's real `reasoning` fields: assistant
 * `blocks[0].kind=reasoning`, `role=reasoning` `message` frames, and
 * `TaskEventDto.thinking`/`thinking_duration_ms`. No Orca host RPC, no journal
 * submissions, no invented fields, no placeholder thinking.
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
import { formatNativeChatDuration } from '../../vendor/orca/src/shared/native-chat/transcript/turns/native-chat-duration'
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
  readonly event?: TaskEventDto
  readonly attachmentTitles?: readonly string[]
  readonly id: string
  readonly role: 'user' | 'assistant' | 'reasoning' | 'tool'
  readonly text: string
  readonly timestamp: number
  readonly turnId: string | null
  readonly state?: 'completed'
  /** Orca `nativeChatReasoningHeadline`'s `thoughtFor` branch normally
   * subtracts `timestamp` from `completedAt`. Pivot2's kernel does not publish
   * a thinking start/end pair, so on a reasoning row this is the provider's own
   * `duration_ms` span replayed as an offset — never a local clock. Rows with
   * no upstream span leave both headline inputs unset and draw 「推理」. */
  readonly completedAt?: number
  /** Orca NativeChatToolCallBlock[] for this row (kernel tool-ish events only). */
  readonly tools: readonly OrcaToolCall[]
}

export interface OrcaToolCall {
  readonly task?: WorkItemDto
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

/** Orca `nativeChatSemanticRowId` (native-chat-types.ts:362-366): a split
 * reasoning row is ordered by its provider row's id, and
 * `nativeChatMessagesShareTranscriptRow` says that row "shares its provider
 * row's key, before that row's answer". Orca writes the id as
 * `<providerId>:reasoning`; the adapter's kernel-shaped ids are
 * `reasoning_{turn_id}` (main-brain turn) / `thinking:{event.id}` (worker
 * thinking event), so the projection supplies the provider row explicitly in
 * `splitOf` instead of parsing a suffix. Only rows really split from a provider
 * row present in this projection are listed; a worker frame whose event has not
 * been read yet keeps its own id and its own kernel-stamped time. */
type OrcaSplitReasoning = ReadonlyMap<string, OrcaChatMessage>

/** Orca `compareNativeChatMessagesByTime`
 * (shared/native-chat/transcript/native-chat-transcript-projection.ts:20-41):
 * timestamp, then semantic row id, with split reasoning before its provider's
 * answer (`Number(bReasoning) - Number(aReasoning)`). Orca's own split producer
 * (`opencode/transcript-opencode-part-blocks.ts:25-40`) spreads `...message`,
 * so both pieces also share the provider's clock; Pivot2's `role=reasoning`
 * `message` SSE frame is stamped by `publish_turn` a few ms AFTER the settled
 * assistant message, and would otherwise still sort below the answer. Replaying
 * the provider's own `created_at` on the split row is that clock rule, not a
 * local clock: no timestamp is invented. The previous
 * `timestamp || id.localeCompare` put `msg_…` / `evt_…` before
 * `reasoning_…` / `thinking:…` on equal timestamps (C3 / G2). */
function compareOrcaMessagesByTime(splitOf: OrcaSplitReasoning): (a: OrcaChatMessage, b: OrcaChatMessage) => number {
  return (a, b) => {
    const aProvider = splitOf.get(a.id)
    const bProvider = splitOf.get(b.id)
    const aId = aProvider?.id ?? a.id
    const bId = bProvider?.id ?? b.id
    const aAt = aProvider?.timestamp ?? a.timestamp
    const bAt = bProvider?.timestamp ?? b.timestamp
    if (aAt !== bAt) return aAt - bAt
    const aReasoning = aId !== a.id
    const bReasoning = bId !== b.id
    if (aId < bId) return -1
    if (aId > bId) return 1
    return Number(bReasoning) - Number(aReasoning)
  }
}

/** Orca's split-reasoning clock: the two pieces of one provider row share its
 * timestamp (`opencodeMessages` spreads `...message` onto both). Pivot2's
 * kernel reads the same thinking back as the assistant's first `kind=reasoning`
 * block or a `role=reasoning` SSE frame a few ms later; both are replayed at
 * the provider row's own `created_at`. No local clock, no invented span. */
function placeSplitRows(rows: readonly OrcaChatMessage[], splitOf: OrcaSplitReasoning): OrcaChatMessage[] {
  return rows.map((row) => {
    const provider = splitOf.get(row.id)
    return provider && provider.timestamp !== row.timestamp
      ? { ...row, timestamp: provider.timestamp,
        completedAt: row.completedAt === undefined ? undefined
          : provider.timestamp + (row.completedAt - row.timestamp) }
      : row
  })
}

/** Kernel `reasoning_text()` / `event_reasoning_fields`: only a real
 * `{"kind":"reasoning","text":...}` block or a positive provider-reported
 * `duration_ms` counts. A null duration stays null (no local clock fallback),
 * and ordinary assistant prose is never reclassified as thinking. */
export function orcaThinking(block: unknown): { text: string; durationMs: number | null } | null {
  if (!block || typeof block !== 'object' || (block as { kind?: unknown }).kind !== 'reasoning') return null
  const text = (block as { text?: unknown }).text
  if (typeof text !== 'string' || !text.trim()) return null
  const dur = (block as { duration_ms?: unknown }).duration_ms
  return { text, durationMs: typeof dur === 'number' && Number.isFinite(dur) && dur >= 0 ? dur : null }
}

/** One Orca reasoning row from real kernel thinking. `completedAt` is Orca's
 * headline input; `duration_ms` is the provider's span, converted to seconds
 * by `nativeChatReasoningHeadline` through Orca's `formatNativeChatDuration`.
 * No duration => no `completedAt` => 「推理」, never a made-up span. */
function orcaReasoning(input: {
  readonly id: string
  readonly text: string
  readonly timestamp: number
  readonly turnId: string | null
  readonly durationMs: number | null
}): OrcaChatMessage {
  return {
    id: input.id,
    role: 'reasoning',
    text: input.text,
    timestamp: input.timestamp,
    turnId: input.turnId,
    state: 'completed',
    completedAt: input.durationMs === null ? undefined : input.timestamp + input.durationMs,
    tools: [],
  }
}

/** `TaskEventDto.thinking` / `thinking_duration_ms`: the same real thinking as
 * its `role=reasoning` SSE frame, whose `id` is this event's id. Only
 * `kind == 'progress'` events with a non-null, non-blank `thinking` count;
 * the event's own kind is never overwritten. */
export function orcaEventThinking(event: TaskEventDto): { text: string; durationMs: number | null } | null {
  if (event.kind !== 'progress' || typeof event.thinking !== 'string' || !event.thinking.trim()) return null
  const dur = event.thinking_duration_ms
  return { text: event.thinking, durationMs: typeof dur === 'number' && Number.isFinite(dur) && dur >= 0 ? dur : null }
}

/** Orca's three Chinese reasoning headlines, from the provider's own span:
 * 「思考了 {duration}」/「已思考」/「推理」. Used to check that a non-null
 * `duration_ms` really reaches `OrcaReasoningRow` without a local clock. */
export function orcaReasoningHeadlineDuration(durationMs: number | null): string | null {
  if (durationMs === null) return null
  return formatNativeChatDuration(Math.max(1, durationMs / 1000))
}

/** Only an explicit read can be grouped as a read. A path also occurs on edits,
 * and registering a report says nothing about which files the worker opened. */
function toolCallOf(event: TaskEventDto): OrcaToolCall | null {
  if (event.kind !== 'progress' || !event.path || !/^读取(?:\s|$)/.test(event.summary)) return null
  return { id: event.id, name: 'read', input: event.path, state: 'completed' }
}

function attachmentTitles(message: MessageDto): string[] {
  if (message.role !== 'user') return []
  return (message.blocks ?? []).flatMap((block) => block.kind === 'attachments' && Array.isArray(block.items)
    ? block.items.flatMap((file) => typeof file?.title === 'string' ? [file.title] : []) : [])
}

/* ── Layer 1: global Super Agent conversation ─────────────────────────────── */

/** `ConsoleState.messages` (task_ref === null) → Orca message rows, in Orca's
 * transcript order (compareNativeChatMessagesByTime). No journal position
 * exists, so the kernel's `created_at` is the only clock key.
 *
 * Real thinking arrives twice for one main-brain turn: as a `role=reasoning`
 * `message` SSE frame (`id=reasoning_{turn_id}`) and as the FIRST `blocks` entry
 * of that turn's assistant `MessageDto` in the snapshot / GET /messages. They
 * are the same provider text, so pick one per `turn_id`; an SSE row wins when
 * both are present. Task-bound worker thinking frames (`task_id`) belong to
 * layer 2, never here. */
function taskTurns(state: ConsoleState) {
  return new Set(state.messages.filter((m) => m.role === 'user' && m.turn_id && orcaMessageTaskRef(m))
    .map((m) => m.turn_id))
}

export function orcaGlobalMessages(state: ConsoleState): readonly OrcaChatMessage[] {
  const scoped = taskTurns(state)
  const unbound = state.messages.filter((message) =>
    !scoped.has(message.turn_id) && !message.task_id && orcaMessageTaskRef(message) === null)
  const turnsWithSseThinking = new Set<string>()
  for (const message of unbound) {
    if (message.role !== 'reasoning' || !message.turn_id) continue
    if (orcaThinking((message.blocks ?? []).find((candidate) => candidate.kind === 'reasoning')) ||
      (typeof message.text === 'string' && message.text.trim())) turnsWithSseThinking.add(message.turn_id)
  }
  const rows: OrcaChatMessage[] = []
  /** Orca's split-reasoning key: the assistant provider row this thinking was
   * split from. The kernel's durable copy is that assistant's first
   * `kind=reasoning` block; the `role=reasoning` SSE frame for the same turn
   * is the live copy of the same provider thinking. Both share the turn's
   * assistant row's id so Orca's comparator puts ONE brain row above the
   * answer, even though the SSE frame arrives after the settled messages. */
  const splitOf = new Map<string, OrcaChatMessage>()
  const assistantRows = new Map<string, OrcaChatMessage>()
  for (const message of unbound) {
    const at = stamp(message.created_at)
    if (message.role === 'reasoning') continue
    const row: OrcaChatMessage = {
      id: message.id,
      role: message.role === 'user' ? ('user' as const) : ('assistant' as const),
      text: message.text,
      attachmentTitles: attachmentTitles(message),
      timestamp: at,
      turnId: message.turn_id,
      state: message.status === 'done' || message.status === 'failed' || message.status === 'aborted'
        ? ('completed' as const) : undefined,
      tools: [] as readonly OrcaToolCall[],
    }
    rows.push(row)
    if (message.role === 'assistant' && message.turn_id) assistantRows.set(message.turn_id, row)
  }
  for (const message of unbound) {
    const at = stamp(message.created_at)
    if (message.role === 'reasoning') {
      if (message.turn_id) {
        const provider = assistantRows.get(message.turn_id)
        if (provider) splitOf.set(message.id, provider)
      }
      // The SSE frame's `text` and `blocks[0].text` are the same real thinking;
      // prefer the block (it also carries the provider's duration_ms).
      const block = orcaThinking((message.blocks ?? []).find((candidate) => candidate.kind === 'reasoning'))
        ?? (typeof message.text === 'string' && message.text.trim()
          ? { text: message.text, durationMs: null } : null)
      if (!block) continue // no real thinking => no row, no placeholder
      rows.push(orcaReasoning({ id: message.id, text: block.text, timestamp: at,
        turnId: message.turn_id, durationMs: block.durationMs }))
      continue
    }
    // A settled assistant message's first `kind=reasoning` block IS this turn's
    // real thinking. Only project it when no SSE reasoning frame for the same
    // turn_id is already held, so the two copies never draw two rows.
    if (message.role === 'assistant' && message.turn_id && !turnsWithSseThinking.has(message.turn_id)) {
      const block = (message.blocks ?? []).map(orcaThinking).find((value) => value !== null)
      if (block) {
        const id = `reasoning_${message.turn_id}`
        const provider = assistantRows.get(message.turn_id)
        if (provider) splitOf.set(id, provider)
        rows.push(orcaReasoning({ id, text: block.text,
          timestamp: at, turnId: message.turn_id, durationMs: block.durationMs }))
      }
    }
  }
  return placeSplitRows(rows, splitOf).sort(compareOrcaMessagesByTime(splitOf))
}

/** The task conversation a reasoning SSE frame belongs to: one `task_id`
 * per worker thinking event, matched against its `MessageDto.id` at layer 2.
 * Main-brain turn frames have `turn_id` and no `task_id`, so they never leak
 * into a task's own conversation. */
export function orcaTaskThinking(
  messages: readonly MessageDto[], taskId: string,
): ReadonlyMap<string, { text: string; durationMs: number | null }> {
  const out = new Map<string, { text: string; durationMs: number | null }>()
  for (const message of messages) {
    if (message.role !== 'reasoning' || message.task_id !== taskId || message.turn_id) continue
    const block = orcaThinking((message.blocks ?? []).find((candidate) => candidate.kind === 'reasoning'))
      ?? (typeof message.text === 'string' && message.text.trim()
        ? { text: message.text, durationMs: null } : null)
    if (block) out.set(message.id, block)
  }
  return out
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
export function orcaTurnTimings(state: ConsoleState, rows?: readonly OrcaChatMessage[]): readonly OrcaTurnTiming[] {
  const messages = rows?.filter((row) => row.turnId) ?? orcaGlobalMessages(state)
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
  if (state.activeTurnId && !rows && !taskTurns(state).has(state.activeTurnId)) {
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
  if (taskTurns(state).has(turnId)) return []
  const items = new Map(state.items.map((item) => [item.id, item]))
  const calls: OrcaToolCall[] = []
  for (const message of state.messages) {
    if (message.turn_id !== turnId || orcaMessageTaskRef(message) !== null) continue
    for (const [index, block] of (message.blocks ?? []).entries()) {
      if (block.kind !== 'task_ref') continue
      const id = block.task_ref ?? block.task_id
      if (typeof id === 'string' && id) calls.push({
        id: `${message.id}:${index}`,
        name: 'agent',
        input: items.get(id)?.goal ?? id,
        task: items.get(id),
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
  const scoped = taskTurns(state)
  for (const message of state.messages) {
    if (scoped.has(message.turn_id)) continue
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
  /** `role=reasoning` `message` SSE frames bound to this task (`task_id`,
   * `turn_id=null`, `id` = the `TaskEventDto.id`). They are the SAME real
   * thinking as `events[].thinking`, so the event wins and the SSE row only
   * supplies thinking that has not been read back through GET /user/tasks/{id}
   * yet. No new events or ids are invented. */
  readonly thinkingSse?: ReadonlyMap<string, { text: string; durationMs: number | null }>
}): readonly OrcaChatMessage[] {
  const rows: OrcaChatMessage[] = []
  /** Orca `nativeChatSemanticRowId` / `compareNativeChatMessagesByTime`: a
   * thinking row split from a provider row sorts on that provider row's id and
   * draws BEFORE it. A worker `type=thinking` frame is one `progress` event,
   * so its ordinary progress row is the provider row; a main-brain turn's
   * `role=reasoning` frame is split from that turn's assistant reply. */
  const splitOf = new Map<string, OrcaChatMessage>()
  const providerById = new Map<string, OrcaChatMessage>()
  const taskId = input.item.id
  const sseThinking = new Map(input.thinkingSse ?? [])
  const messages = input.messages ?? []
  // A main-brain turn's `role=reasoning` SSE frame (`id=reasoning_{turn_id}`,
  // `turn_id` set, no `task_id`) is the same data as that turn's assistant
  // `blocks[0].kind=reasoning`. Only the turn-level copy is relevant here;
  // worker frames carry `task_id` and are matched by event id above.
  const taskTurnKeys = new Set(messages
    .filter((m) => m.role === 'user' && m.turn_id && orcaMessageTaskRef(m) === taskId)
    .map((m) => m.turn_id!))
  const taskTurnSseThinking = new Set<string>()
  for (const message of messages) {
    if (message.role === 'reasoning' && message.turn_id && !message.task_id &&
      (orcaThinking((message.blocks ?? []).find((b) => b.kind === 'reasoning')) ||
        (typeof message.text === 'string' && message.text.trim()))) taskTurnSseThinking.add(message.turn_id)
  }
  for (const event of input.events) {
    if (isHeartbeatEvent(event.kind)) continue
    const at = stamp(event.occurred_at)
    // `kind == 'progress' && thinking != null`: the kernel's real worker
    // `type=thinking` frame. Its `EventView.kind` stays `progress`, so the
    // ordinary progress row still draws; only the thinking row is added.
    const thinking = orcaEventThinking(event)
    const tools = toolCallOf(event)
    const provider: OrcaChatMessage = {
      id: event.id,
      role: tools ? 'tool' : 'assistant',
      event,
      text: tools ? '' : event.summary || eventLabel(event.kind),
      timestamp: at,
      turnId: null,
      state: 'completed',
      tools: tools ? [tools] : [],
    }
    rows.push(provider)
    providerById.set(event.id, provider)
    if (thinking) {
      const id = `thinking:${event.id}`
      splitOf.set(id, provider)
      rows.push(orcaReasoning({ id,
        text: thinking.text, timestamp: at, turnId: null, durationMs: thinking.durationMs }))
    }
    // Whether or not the detail has thinking, this event's SSE copy (if any)
    // is the same real event: never draw it as a second row.
    sseThinking.delete(event.id)
  }
  // A worker thinking `message` frame whose event has not arrived in the task
  // detail yet still draws once (by its own event id), then dedupes above.
  // There is no provider row to share until the event arrives, so the frame
  // keeps its own id and sorts by the kernel-stamped arrival time only.
  for (const [id, thinking] of sseThinking) {
    const frame = messages.find((m) => m.id === id)
    rows.push(orcaReasoning({ id: `thinking:${id}`, text: thinking.text,
      timestamp: stamp(frame?.created_at), turnId: null, durationMs: thinking.durationMs }))
  }
  // A main-brain reasoning SSE frame for a task-bound turn is still this
  // task's real thinking; draw it once by turn_id when no assistant block or
  // task event has supplied that turn's thinking already.
  const taskAssistantByTurn = new Map<string, OrcaChatMessage>()
  for (const message of messages) {
    if (message.role !== 'assistant' || !message.turn_id || !taskTurnKeys.has(message.turn_id)) continue
    taskAssistantByTurn.set(message.turn_id, {
      id: message.id, role: 'assistant', text: message.text,
      timestamp: stamp(message.created_at), turnId: message.turn_id,
      state: message.status === 'done' || message.status === 'failed' || message.status === 'aborted'
        ? 'completed' : undefined,
      tools: [],
    })
  }
  for (const message of messages) {
    if (message.role !== 'reasoning' || !message.turn_id || message.task_id) continue
    const block = orcaThinking((message.blocks ?? []).find((b) => b.kind === 'reasoning'))
      ?? (typeof message.text === 'string' && message.text.trim()
        ? { text: message.text, durationMs: null } : null)
    // Only a turn whose messages really belong to this task; draw one row by
    // turn_id, never the same provider text twice.
    const id = `reasoning_${message.turn_id}`
    if (!block || rows.some((row) => row.id === id) || !taskTurnKeys.has(message.turn_id)) continue
    const provider = taskAssistantByTurn.get(message.turn_id)
    if (provider) splitOf.set(id, provider)
    rows.push(orcaReasoning({ id, text: block.text,
      timestamp: stamp(message.created_at), turnId: message.turn_id, durationMs: block.durationMs }))
    taskTurnSseThinking.add(message.turn_id)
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
  // A task-bound user turn uses the SAME main-brain flow as the global
  // conversation, so its assistant reply carries the same first
  // `kind=reasoning` block. `commit_turn` copies the user's `task_ref` onto
  // that assistant (`_assistant_task_ref_blocks`), so the turn's user row is
  // the binding: an assistant's `task_ref` block also stands for a dispatch
  // reference in the global conversation and is not a scope on its own.
  for (const message of messages) {
    // D2 / native-chat-subagent-scope: a task conversation draws only messages
    // the kernel actually addressed to this task (MessageSubmissionDto.task_ref
    // → MessageDto.blocks[].task_ref). An assistant's own `blocks[].task_id`
    // dispatch references are global conversation content, not task messages.
    if (message.role === 'reasoning' ||
      (message.role === 'user' ? orcaMessageTaskRef(message) !== taskId
        : !message.turn_id || !taskTurnKeys.has(message.turn_id))) continue
    const row: OrcaChatMessage = {
      id: message.id,
      role: message.role === 'user' ? 'user' : 'assistant',
      text: message.text,
      attachmentTitles: attachmentTitles(message),
      timestamp: stamp(message.created_at),
      turnId: message.turn_id,
      state: message.status === 'done' || message.status === 'failed' || message.status === 'aborted'
        ? 'completed' : undefined,
      tools: [],
    }
    rows.push(row)
    if (message.role === 'assistant' && message.turn_id) {
      taskAssistantByTurn.set(message.turn_id, row)
      providerById.set(row.id, row)
      if (!taskTurnSseThinking.has(message.turn_id)) {
        const block = (message.blocks ?? []).map(orcaThinking).find((value) => value !== null)
        if (block) {
          const id = `reasoning_${message.turn_id}`
          splitOf.set(id, row)
          rows.push(orcaReasoning({ id, text: block.text,
            timestamp: row.timestamp, turnId: message.turn_id, durationMs: block.durationMs }))
        }
      }
    }
  }
  // Only now can a `role=reasoning` SSE frame be tied to the task's assistant
  // reply: Orca's split row shares its provider row's id AND clock. Until that
  // reply exists, the frame keeps its own kernel-stamped time and draws once.
  for (const [id, provider] of [...splitOf]) {
    if (providerById.has(provider.id)) continue
    splitOf.delete(id)
  }
  return placeSplitRows(rows, splitOf).sort(compareOrcaMessagesByTime(splitOf))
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
