import { statusFact, taskPresentation, type TaskPresentation } from './workerPresentation'
import { type MessageDto } from '../../contracts/api'
import { type ConsoleState } from '../../lib/store'
import { extractAttachments } from '../../ui/attachmentPreview'
import { orcaMessageTaskRef, type OrcaChatMessage, type OrcaToolCall, type OrcaTurnTiming, stamp, compareOrcaMessagesByTime, placeSplitRows, orcaThinking, orcaReasoning, attachmentTitles } from './orcaChatMessages'
import { acceptedWorkerClaim, taskReferenceFact, type TaskReferenceFact } from './workActivityFacts'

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
      delivery: message.status,
      attachmentTitles: attachmentTitles(message),
      attachments: extractAttachments(message),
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
  const replied = new Set(messages.filter(m => m.role === 'assistant').map(m => m.turnId))
  const keys = nativeChatRowTurnKeys(messages)
  const byTurn = new Map<string, { startedAt: number; lastAt: number; status: string | null }>()
  for (const message of messages) {
    const turnId = keys.get(message.id)
    if (!turnId) continue
    if (message.delivery === 'pending' && turnId !== state.activeTurnId && !replied.has(turnId)) continue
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

/** One dispatch per distinct assistant reference in this conversation.
 * A turn can finish before its tasks arrive or long before the workers do. */
export type DispatchCall = OrcaToolCall & {
  readonly presentation?: TaskPresentation
  readonly referenceFact?: TaskReferenceFact
  readonly workerClaimed?: boolean
}

function dispatchRefs(message: MessageDto, sessionId?: string) {
  if (message.role !== 'assistant' || message.task_id || orcaMessageTaskRef(message) ||
      (sessionId && message.session_id !== sessionId)) return []
  return (message.blocks ?? []).flatMap(block => {
    const id = block.task_ref ?? block.task_id
    return block.kind === 'task_ref' && typeof id === 'string' && id.trim() ? [id] : []
  })
}

export function orcaDispatchedTasks(state: ConsoleState, turnId: string): readonly DispatchCall[] {
  if (taskTurns(state).has(turnId)) return []
  const items = new Map(state.items.map(item => [item.id, item]))
  const calls = new Map<string, DispatchCall>()
  for (const message of state.messages) {
    if (message.turn_id !== turnId) continue
    for (const id of dispatchRefs(message, state.sessionId)) {
      if (calls.has(id)) continue
      const item = items.get(id)
      // Preserve same-session reference navigation in legacy projections.
      // Only a confirmed snapshot scope can supply a new activity fact.
      const task = typeof message.session_id === 'string' && message.session_id.length > 0 &&
        item?.session_id === message.session_id && (!state.sessionId || message.session_id === state.sessionId)
        ? item : undefined
      const referenceFact = taskReferenceFact(state.sessionId, message.session_id, turnId, task)
      const hasCurrentClaim = !!task && state.sessionId === message.session_id && acceptedWorkerClaim(task,
        state.connected && !state.paused && !state.activityResyncing)
      const presentation = task ? taskPresentation(task, state) : statusFact('sync')
      calls.set(id, {
        id: `${turnId}:${id}`, name: 'agent', input: task?.goal ?? '关联任务', task,
        // This is a completed reference, NOT a verdict on the task.
        state: 'completed',
        presentation: presentation.phase === 'claimed' && !hasCurrentClaim ? statusFact('sync') : presentation,
        referenceFact,
        workerClaimed: referenceFact === 'task-created' && hasCurrentClaim,
      })
    }
  }
  return [...calls.values()]
}

export function orcaDispatchedTurnKeys(state: ConsoleState): ReadonlySet<string> {
  const keys = new Set<string>()
  const scoped = taskTurns(state)
  for (const message of state.messages) {
    if (!message.turn_id || scoped.has(message.turn_id)) continue
    if (dispatchRefs(message, state.sessionId).length) keys.add(message.turn_id)
  }
  return keys
}
