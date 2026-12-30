import type { MessageDto } from '../../contracts/api'
import { deliveryRank, unsettled } from '../../lib/messageDelivery'
import { orcaMessageTaskRef } from '../../features/mission/orcaChatMessages'
import type { ConversationAction, ConversationScope, ConversationSessionState } from './conversationTypes'

export function inConversationScope(row: MessageDto, scope: ConversationScope): boolean {
  if (scope.kind === 'global') return !row.task_id && !orcaMessageTaskRef(row) && row.role === 'user'
  if (scope.kind === 'task') return (orcaMessageTaskRef(row) ?? row.task_id ?? null) === scope.taskId
  return row.session_id === `daily:owner:${scope.threadId}` || row.session_id.endsWith(`:${scope.threadId}`)
}

export function settleMessagesWithTurn(
  rows: readonly MessageDto[],
  turns?: Pick<ConversationSessionState, 'activeTurnId' | 'activeTurnStatus' | 'lastTurnStatus'>,
): readonly MessageDto[] {
  if (!turns) return rows
  return rows.map(row => {
    if (row.role !== 'user' || !row.turn_id || !unsettled(row.status)) return row
    if (turns.lastTurnStatus?.turnId === row.turn_id) return { ...row, status: turns.lastTurnStatus.status }
    if (turns.activeTurnId === row.turn_id && turns.activeTurnStatus === 'processing') return { ...row, status: 'processing' }
    return row
  })
}

export function mergeMonotonicMessages(
  live: readonly MessageDto[],
  history: readonly MessageDto[],
  turns?: Pick<ConversationSessionState, 'activeTurnId' | 'activeTurnStatus' | 'lastTurnStatus'>,
): readonly MessageDto[] {
  const byId = new Map(live.map(row => [row.id, row]))
  for (const row of history) {
    const previous = byId.get(row.id)
    if (!previous || (row.role === 'user' && deliveryRank(row) > deliveryRank(previous))) byId.set(row.id, row)
  }
  return settleMessagesWithTurn([...byId.values()], turns)
}

export function conversationReducer<TRequest>(
  state: ConversationSessionState<TRequest>,
  action: ConversationAction<TRequest>,
): ConversationSessionState<TRequest> {
  switch (action.type) {
    case 'HISTORY_MERGED':
      return { ...state, messages: mergeMonotonicMessages(state.messages, action.messages, state) }
    case 'OUTBOX_ENQUEUED':
      return { ...state, outbox: [...state.outbox.filter(item => item.key !== action.entry.key), action.entry] }
    case 'OUTBOX_ACCEPTED':
      return { ...state, outbox: state.outbox.map(item => item.key === action.key
        ? { ...item, state: 'accepted', receipt: action.receipt } : item) }
    case 'OUTBOX_FAILED':
      return { ...state, outbox: state.outbox.map(item => item.key === action.key
        ? { ...item, state: 'failed', error: action.error } : item) }
    case 'OUTBOX_REMOVED':
      return { ...state, outbox: state.outbox.filter(item => item.key !== action.key) }
    case 'OUTBOX_PRUNED': {
      const keys = new Set(action.keys)
      return { ...state, outbox: state.outbox.filter(item => !keys.has(item.key)) }
    }
    case 'STREAM_DELTA':
      return { ...state, stream: { turnId: action.turnId, text: action.text } }
    case 'LIVE_STATUS':
      return { ...state, liveStatus: action.status }
    case 'OFFLINE_CHANGED':
      return { ...state, offline: action.offline }
    case 'RESET':
      return { ...state, ...action.state }
  }
}
