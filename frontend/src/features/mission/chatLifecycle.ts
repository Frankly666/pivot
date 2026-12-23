import type { MessageDto } from '../../contracts/api'
import type { WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import { orcaMessageTaskRef, type OrcaChatMessage } from './orcaChatMessages'

import { deliveryRank, unsettled } from '../../lib/messageDelivery'
export { unsettled }

/** GET, snapshot and the SSE echo can arrive out of order. Only user delivery
 * advances monotonically. Keep live assistant/reasoning bodies when both exist. */
export function mergeChatMessages(live: readonly MessageDto[], history: readonly MessageDto[],
  turns?: Pick<ConsoleState, 'activeTurnId' | 'activeTurnStatus' | 'lastTurnStatus'>): readonly MessageDto[] {
  const byId = new Map(live.map(m => [m.id, m]))
  for (const row of history) {
    const prev = byId.get(row.id)
    if (!prev || (row.role === 'user' && deliveryRank(row) > deliveryRank(prev))) byId.set(row.id, row)
  }
  return [...byId.values()].map(row => {
    if (!turns || row.role !== 'user' || !row.turn_id || !unsettled(row.status)) return row
    if (turns.lastTurnStatus?.turnId === row.turn_id) return { ...row, status: turns.lastTurnStatus.status }
    if (turns.activeTurnId === row.turn_id && turns.activeTurnStatus === 'processing') return { ...row, status: 'processing' }
    return row
  })
}

export function inChat(row: MessageDto, task: string | null) {
  return row.role === 'user' && (orcaMessageTaskRef(row) ?? row.task_id ?? null) === task
}

// Older task details may contain created / leased rather than the current names.
const routine = new Set(['created', 'leased', 'task_created', 'job_dispatched', 'job_leased', 'job_reassigned', 'artifact_registered', 'progress'])

/** Keep exceptional/unknown events and unique conclusions in the main thread.
 * Match only exact, non-empty copies of a durable answer from this task. */
export function activityRows(messages: readonly OrcaChatMessage[]) {
  const replies = new Set(messages.filter(m => m.role === 'assistant' && !m.event && m.text.trim()).map(m => m.text.trim()))
  return new Set(messages.filter(m => m.event && !m.event.thinking && (
    routine.has(m.event.kind) || (m.event.kind === 'completed' && replies.has(m.event.summary.trim()))
  )).map(m => m.id))
}

const INTERNAL_NOISE = new Set([
  'event_rejected', 'transient_error', 'probe_review', 'probe_corrected',
  'gate_approve', 'gate_reject', 'gate_accept', 'gate_rework', 'gate_answer',
  'coordination',
])
const FAILURE_REPLY = /(?:汇总失败|协调失败).*(?:已保留现有记录|请在本卡确认后继续)/

export interface TaskTranscriptClassification {
  readonly processIds: ReadonlySet<string>
  readonly conclusionIds: ReadonlySet<string>
  readonly liveWorkerIds: ReadonlySet<string>
}

/** Separate key conclusions and real active blockers from noisy process/retry history. */
export function classifyTaskTranscript(
  messages: readonly OrcaChatMessage[],
  taskState: WorkItemDto['state'],
): TaskTranscriptClassification {
  const processIds = new Set<string>()
  const conclusionIds = new Set<string>()
  const liveWorkerIds = new Set<string>()
  const done = taskState === 'done'
  const working = taskState === 'working'
  const assistantReplies = messages.filter(m => m.role === 'assistant' && !m.event && m.text.trim())
  const nonFailureReplies = assistantReplies.filter(m => !FAILURE_REPLY.test(m.text))
  const latestConclusion = (nonFailureReplies.at(-1) ?? (done ? assistantReplies.at(-1) : undefined))
  const hasDurableConclusion = Boolean(latestConclusion)
  if (latestConclusion) conclusionIds.add(latestConclusion.id)
  const latestCompletedEvent = [...messages].reverse().find(m => m.event?.kind === 'completed')
  const latestBlockerEvent = [...messages].reverse().find(m => m.event && ['blocked', 'terminal_failure', 'probe_blocked', 'coordination_failed'].includes(m.event.kind))
  const activeFailureVisible = taskState === 'failed' || taskState === 'waiting'

  for (const m of messages) {
    if (m.role === 'user') continue
    if (m.role === 'reasoning') { processIds.add(m.id); continue }
    if (m.role === 'assistant' && !m.event) {
      if (conclusionIds.has(m.id)) continue
      // When a newer conclusion exists (or task is done), collapse stale retries & intermediate status chatter.
      if (hasDurableConclusion && (done || FAILURE_REPLY.test(m.text) || nonFailureReplies.length > 1)) {
        processIds.add(m.id)
      }
      continue
    }
    const ev = m.event
    if (!ev) continue
    if (working && ev.kind === 'progress' && !ev.thinking && ev.summary.trim() && !/^watchdog:/.test(ev.summary.trim())) {
      liveWorkerIds.add(m.id)
      continue
    }
    if (routine.has(ev.kind) || INTERNAL_NOISE.has(ev.kind)) { processIds.add(m.id); continue }
    if (ev.kind === 'completed') {
      if (hasDurableConclusion || (latestCompletedEvent && m.id !== latestCompletedEvent.id)) processIds.add(m.id)
      else conclusionIds.add(m.id)
      continue
    }
    if (['coordination_failed', 'probe_blocked', 'terminal_failure', 'blocked'].includes(ev.kind)) {
      if (done || !activeFailureVisible || (latestBlockerEvent && m.id !== latestBlockerEvent.id)) processIds.add(m.id)
    }
  }
  return { processIds, conclusionIds, liveWorkerIds }
}
