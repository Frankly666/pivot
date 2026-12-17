import type { MessageDto } from '../../contracts/api'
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
