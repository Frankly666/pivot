import type { MessageDto } from '../contracts/api'

/** Only the server can signal that the prior card attempt failed. */
export function cardRetry(row: MessageDto) {
  if (row.role === 'user' && row.task_id && (row.status === 'pending' || row.status === 'processing')) {
    const n = row.blocks?.find(b => b.kind === 'card_retry')?.failures
    if (n === 1 || n === 2) return n
  }
  return 0
}

export const unsettled = (status: MessageDto['status']) => status === 'pending' || status === 'processing'

/** Each retry starts a new pending → processing cycle. A terminal receipt wins. */
export function deliveryRank(row: MessageDto) {
  return unsettled(row.status) ? cardRetry(row) * 2 + Number(row.status === 'processing') : Infinity
}
