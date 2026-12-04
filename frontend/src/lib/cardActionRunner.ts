/**
 * Transitional executor for generic card actions. It branches on `action.kind` and on what the
 * context binds (gate vs task), never on labels or action ids. When the kernel ships
 * `POST /tasks/{id}/actions/{action_id}`, this file is replaced by one call.
 */

import type { CardActionRequest } from '../contracts/api'
import { createSubmission, submitWithReconciliation } from './submissions'
import type { KernelTransport } from './transport'

export class CardActionError extends Error {
  constructor(message: string, readonly expired: boolean) {
    super(message)
    this.name = 'CardActionError'
  }
}

export async function executeCardAction(transport: KernelTransport, request: CardActionRequest): Promise<void> {
  const { action, context, commandId, text } = request
  if (action.kind === 'link') {
    if (!action.href) throw new CardActionError('动作缺少链接。', false)
    window.open(transport.resolveHref(action.href), '_blank', 'noopener,noreferrer')
    return
  }
  if (action.kind === 'followup') {
    if (!context.taskId) throw new CardActionError('动作缺少目标任务。', false)
    await submitWithReconciliation(transport, createSubmission(text ?? '', context.taskId, []))
    return
  }
  if (context.gateId && context.decision) {
    await transport.resolveGate(context.gateId, commandId, context.decision, text)
    return
  }
  if (context.taskId) {
    await transport.cancelWorkItem(context.taskId, commandId)
    return
  }
  throw new CardActionError('动作没有可执行的目标。', false)
}
