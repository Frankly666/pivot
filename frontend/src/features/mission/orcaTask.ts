import { type GateDto, type MessageDto, type TaskEventDto, type WorkItemDto } from '../../contracts/api'
import { cardRetry } from '../../lib/messageDelivery'
import { eventLabel, isHeartbeatEvent } from '../../lib/labels'
import { extractAttachments } from '../../ui/attachmentPreview'
import { orcaMessageTaskRef, type OrcaChatMessage, stamp, compareOrcaMessagesByTime, placeSplitRows, orcaThinking, orcaReasoning, orcaEventThinking, toolCallOf, attachmentTitles } from './orcaChatMessages'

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
  // Coordinator writes a short event alongside its durable reply. Keep the full
  // reply here and the event in TaskFlow. Older snapshots can lack the reply.
  const replies = new Set(messages.filter(m => m.task_id === taskId && m.role === 'assistant')
    .map(m => m.text.slice(0, 220).trim()))
  for (const event of input.events) {
    if ((event.kind === 'coordination' || event.kind === 'coordination_failed') &&
      !event.thinking && replies.has(event.summary.trim())) continue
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
        : message.task_id !== taskId && (!message.turn_id || !taskTurnKeys.has(message.turn_id)))) continue
    const row: OrcaChatMessage = {
      id: message.id,
      role: message.role === 'user' ? 'user' : 'assistant',
      text: message.text,
      delivery: message.status,
      retryCount: cardRetry(message) || undefined,
      attachmentTitles: attachmentTitles(message),
      attachments: extractAttachments(message),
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
