import { type MessageDto, type TaskEventDto, type WorkItemDto } from '../../contracts/api'
import { type ChatAttachmentItem } from '../../ui/attachmentPreview'
import { formatNativeChatDuration } from '../../vendor/orca/src/shared/native-chat/transcript/turns/native-chat-duration'

/** Orca's conversation scope: `MessageSubmissionDto.task_ref` reaches the
 * kernel as a `MessageDto.blocks[].task_ref` (today `task_id` inside a
 * `task_ref` block) on the USER message. An ASSISTANT reply's `task_ref`
 * blocks are dispatch references (the global conversation's own content),
 * not a binding of that reply to a task conversation. Multica's
 * `messageTaskRef` deliberately treats both as comment bindings; Orca's
 * subagent-scope transcript must not (D2 / C3). */
export function orcaMessageTaskRef(message: MessageDto): string | null {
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
  readonly delivery?: MessageDto['status']
  readonly retryCount?: number
  readonly event?: TaskEventDto
  readonly attachmentTitles?: readonly string[]
  readonly attachments?: readonly ChatAttachmentItem[]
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

export const stamp = (iso: string | null | undefined): number => {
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
export function compareOrcaMessagesByTime(splitOf: OrcaSplitReasoning): (a: OrcaChatMessage, b: OrcaChatMessage) => number {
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
export function placeSplitRows(rows: readonly OrcaChatMessage[], splitOf: OrcaSplitReasoning): OrcaChatMessage[] {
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
export function orcaReasoning(input: {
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
export function toolCallOf(event: TaskEventDto): OrcaToolCall | null {
  if (event.kind !== 'progress' || !event.path || !/^读取(?:\s|$)/.test(event.summary)) return null
  return { id: event.id, name: 'read', input: event.path, state: 'completed' }
}

export function attachmentTitles(message: MessageDto): string[] {
  if (message.role !== 'user') return []
  return (message.blocks ?? []).flatMap((block) => block.kind === 'attachments' && Array.isArray(block.items)
    ? block.items.flatMap((file) => typeof file?.title === 'string' ? [file.title] : []) : [])
}
