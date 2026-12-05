/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__cardActionRunner.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:668 (data-act="att-preview")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/**
 * Transitional executor for generic card actions. It branches on `action.kind` and on what the
 * context binds (gate vs task), never on labels or action ids. When the kernel ships
 * `POST /tasks/{id}/actions/{action_id}`, this file is replaced by one call.
 *
 * `commandId` is the idempotency key of one execution: for a gate decision it is the
 * `decision_id`, for a cancel the `X-Command-Id`, for a followup the `client_message_id`
 * (so a retry after a failure keeps the same identity and the server can dedupe).
 */

import type { CardActionRequest } from '../contracts/api'
import { submitWithReconciliation } from './submissions'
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
    const submission = { client_message_id: commandId, text: text ?? '', task_ref: context.taskId, attachments: [] }
    await submitWithReconciliation(transport, submission)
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

export interface CardActionBatchResult {
  readonly ok: number
  readonly failed: readonly { readonly request: CardActionRequest; readonly message: string }[]
}

/** Quick review: loop over many cards on the client; one failure does not stop the rest. */
export async function runCardActionBatch(transport: KernelTransport, requests: readonly CardActionRequest[]): Promise<CardActionBatchResult> {
  let ok = 0
  const failed: { request: CardActionRequest; message: string }[] = []
  for (const request of requests) {
    try {
      await executeCardAction(transport, request)
      ok += 1
    } catch (cause) {
      failed.push({ request, message: cause instanceof Error ? cause.message : '动作执行失败' })
    }
  }
  return { ok, failed }
}
