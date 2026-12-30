/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__submissions.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { MessageDto, MessageReceiptDto, MessageSubmissionDto, TaskPriority } from '../contracts/api'
import { TransportError } from './transport'

export interface SubmissionTransport {
  sendMessage(submission: MessageSubmissionDto): Promise<MessageReceiptDto>
  fetchSnapshot(): Promise<{ messages: readonly SubmissionMessage[] }>
}

interface SubmissionMessage extends MessageDto {
  readonly status: MessageReceiptDto['status']
}

export function receiptFromMessage(message: SubmissionMessage): MessageReceiptDto | null {
  if (!message.turn_id || message.status === 'pending' || message.status === 'processing') return null
  return { message_id: message.id, session_id: message.session_id, client_message_id: message.client_message_id, turn_id: message.turn_id, status: message.status, duplicate: true }
}

export function createClientMessageId(): string {
  const value = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`
  return `cm_${value}`
}

export function createSubmission(text: string, taskRef: string | null, handles: readonly string[], priority?: TaskPriority): MessageSubmissionDto {
  return {
    client_message_id: createClientMessageId(), text, task_ref: taskRef, attachments: handles.map((handle) => ({ handle })),
    ...(taskRef === null && priority !== undefined ? { priority } : {}),
  }
}

export function sameSubmission(a: MessageSubmissionDto, b: MessageSubmissionDto): boolean {
  return a.priority === b.priority && a.worker_model === b.worker_model && a.worker_executor === b.worker_executor && a.worker_template === b.worker_template && a.text === b.text && a.task_ref === b.task_ref && JSON.stringify(a.attachments) === JSON.stringify(b.attachments)
}

export async function submitWithReconciliation(transport: SubmissionTransport, submission: MessageSubmissionDto): Promise<MessageReceiptDto> {
  try {
    return await transport.sendMessage(submission)
  } catch (cause) {
    if (cause instanceof TransportError && cause.status < 500 && cause.status !== 408) throw cause
    try {
      const snapshot = await transport.fetchSnapshot()
      const found = snapshot.messages.find((message) => message.client_message_id === submission.client_message_id)
      const receipt = found ? receiptFromMessage(found) : null
      if (receipt) return receipt
    } catch { /* retain the original send failure when reconciliation is unavailable */ }
    try {
      return await transport.sendMessage(submission)
    } catch {
      throw cause
    }
  }
}
