import type { MessageDto, MessageReceiptDto, MessageSubmissionDto } from '../contracts/api'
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

export function createSubmission(text: string, taskRef: string | null, handles: readonly string[]): MessageSubmissionDto {
  return { client_message_id: createClientMessageId(), text, task_ref: taskRef, attachments: handles.map((handle) => ({ handle })) }
}

export function sameSubmission(a: MessageSubmissionDto, b: MessageSubmissionDto): boolean {
  return a.text === b.text && a.task_ref === b.task_ref && JSON.stringify(a.attachments) === JSON.stringify(b.attachments)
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
