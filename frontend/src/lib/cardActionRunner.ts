/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__cardActionRunner.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:668 (data-act="att-preview")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/**
 * Card action executor.
 *
 * A kernel action (`cancel`, `gate:<gate_id>:<decision>`, `followup:<i>`) is ONE call:
 * `POST /user/tasks/{task_id}/actions/{action_id}` with `{command_id, text?}`, the id going back
 * verbatim (ADR-0004 §5). `link` is opened by the frontend. A session-level gate has no kernel
 * task, and an id from the local fallback projection (no `item.actions`) has no kernel counterpart;
 * both keep the legacy endpoints until the kernel derives them.
 *
 * `commandId` is the idempotency key of one execution: it is the `command_id` body field of the
 * action call, the `decision_id` of a legacy gate resolve, the `X-Command-Id` of a legacy cancel and
 * the `client_message_id` of a legacy followup (so a retry keeps the same identity and the server dedupes).
 */

import type { CardActionRequest, TaskDetailDto, WorkItemDto } from '../contracts/api'
import { resultAction } from '../registry/contributions'
import { submitWithReconciliation } from './submissions'
import type { KernelTransport } from './transport'

export class CardActionError extends Error {
  constructor(message: string, readonly expired: boolean) {
    super(message)
    this.name = 'CardActionError'
  }
}

/** `gate:<gate_id>:<decision>` (ADR-0004 §2); the gate id may itself contain colons. */
export function kernelGateAction(id: string): { readonly gateId: string; readonly decision: string } | null {
  const parts = id.split(':')
  if (parts[0] !== 'gate' || parts.length < 3 || !parts[parts.length - 1]) return null
  return { gateId: parts.slice(1, -1).join(':'), decision: parts[parts.length - 1] }
}

/** Ids the kernel derives and executes: `cancel`, `gate:<gate_id>:<decision>`, `followup:<i>`. */
export function isKernelActionId(id: string): boolean {
  return id === 'cancel' || kernelGateAction(id) !== null || /^followup:\d+$/.test(id)
}

/** Only a current, owner-projected action can create a read-only follow-up task.
 * No text, user-defined URL or model override is accepted here. */
export async function executeResultAction(transport: KernelTransport, item: WorkItemDto, detail: TaskDetailDto,
  id: string, commandId: string): Promise<WorkItemDto> {
  if (!id || !commandId || resultAction(item, detail)?.id !== id) throw new CardActionError('操作已更新，请刷新。', true)
  const { task, created_task: created } = await transport.runTaskAction(item.id, id, commandId)
  if (task?.id !== item.id || task.session_id !== item.session_id || task.iteration !== item.iteration ||
    !created?.id || created.id === item.id || created.session_id !== item.session_id || created.after_task_id !== item.id ||
    created.plugin !== item.plugin || created.access !== 'readonly') throw new CardActionError('尚未核对新任务。', false)
  return created
}

export async function executeCardAction(transport: KernelTransport, request: CardActionRequest): Promise<void> {
  const { action, context, commandId, text } = request
  if (action.id.startsWith('followup:') && !isKernelActionId(action.id)) {
    throw new CardActionError('不支持的后续任务操作。', true)
  }
  if (action.kind === 'link') {
    if (!action.href) throw new CardActionError('动作缺少链接。', false)
    window.open(transport.resolveHref(action.href), '_blank', 'noopener,noreferrer')
    return
  }
  if (!context.taskId) {
    // Session-level gate (no kernel task to POST to): the legacy resolve endpoint is its only target.
    if (context.gateId && context.decision) {
      await transport.resolveGate(context.gateId, commandId, context.decision, text)
      return
    }
    throw new CardActionError('动作没有可执行的目标。', false)
  }
  if (isKernelActionId(action.id)) {
    await transport.runTaskAction(context.taskId, action.id, commandId, text)
    return
  }
  // Transitional fallback ids (no `item.actions`): `quick` / `sheet:*` → message, `gate:<decision>` → resolve, else cancel.
  if (action.kind === 'followup') {
    const submission = { client_message_id: commandId, text: text ?? '', task_ref: context.taskId, attachments: [] }
    await submitWithReconciliation(transport, submission)
    return
  }
  if (context.gateId && context.decision) {
    await transport.resolveGate(context.gateId, commandId, context.decision, text)
    return
  }
  await transport.cancelWorkItem(context.taskId, commandId)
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
