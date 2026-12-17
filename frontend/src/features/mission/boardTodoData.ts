import { z } from 'zod'
import type { MessageDto, MessageReceiptDto, WorkItemDto } from '../../contracts/api'

const token = z.string().min(1).max(128)
export const todoRecord = z.object({
  id: token, revision: token, text: z.string().trim().min(1).max(4000),
  project: z.string().min(1).max(1024).nullable(), updatedAt: z.number(),
  handoff: z.object({
    clientId: token, turnId: token.optional(), consumedBy: token.optional(),
    status: z.enum(['pending', 'processing', 'done', 'failed', 'aborted']).optional(),
    grouped: z.boolean().optional(), taskIds: z.array(token).max(50),
  }).optional(),
})
export type TodoRecord = z.infer<typeof todoRecord>
type Handoff = NonNullable<TodoRecord['handoff']>
export type Delivery = {
  request: { client_message_id: string }
  receipt?: MessageReceiptDto
  error?: string
}

export interface BoardTodo extends Omit<TodoRecord, 'handoff'> {
  status: 'draft' | 'editing' | 'sending' | 'unknown' | 'received' | 'review' | 'linked'
  label: string
  taskIds: readonly string[]
  locked: boolean
  canHandoff: boolean
}

/** A message receipt acknowledges the input, not dispatch. Only a committed
 * user row tells us which turn consumed it. The snapshot is a bounded window:
 * retain positive links when an older card or message drops out of it. */
export function reconcileTodo(record: TodoRecord, session: string, messages: readonly MessageDto[],
  items: readonly WorkItemDto[], receipt?: MessageReceiptDto): Handoff | undefined {
  const sent = record.handoff
  if (!sent) return
  const accepted = receipt?.session_id === session && receipt.client_message_id === sent.clientId ? receipt : undefined
  const own = messages.find(m => m.session_id === session && m.role === 'user' &&
    m.client_message_id === sent.clientId && !m.task_id && !m.blocks.some(b => b.kind === 'task_ref'))
  const turnId = sent.turnId ?? own?.turn_id ?? accepted?.turn_id
  if (!turnId) return sent
  const message = own?.turn_id === turnId ? own : undefined
  const observed = message?.status ?? (accepted?.turn_id === turnId ? accepted.status : undefined)
  const settled = sent.status && !['pending', 'processing'].includes(sent.status)
  const status = settled || (sent.status === 'processing' && observed === 'pending') ? sent.status : observed ?? sent.status
  const consumedBy = sent.consumedBy ?? (message?.status === 'done' ? message.consumed_by_turn_id : undefined) ?? undefined
  if (!consumedBy || status !== 'done') return { ...sent, turnId, status }
  const grouped = sent.grouped || consumedBy !== turnId || messages.some(m => m.session_id === session &&
    m.role === 'user' && m.consumed_by_turn_id === consumedBy && m.client_message_id !== sent.clientId)
  const ids = new Set(sent.taskIds)
  for (const item of items) {
    if (item.session_id === session && item.created_by_turn === consumedBy &&
      (!record.project || item.repo?.trim() === record.project) && ids.size < 50) ids.add(item.id)
  }
  return { ...sent, turnId, status, consumedBy, grouped, taskIds: [...ids] }
}

export function presentTodo(record: TodoRecord, editing: boolean, delivery?: Delivery): BoardTodo {
  const { handoff, ...base } = record
  const taskIds = handoff?.taskIds ?? []
  const result = (status: BoardTodo['status'], label: string, locked = false, canHandoff = false): BoardTodo =>
    ({ ...base, status, label, locked, canHandoff, taskIds })
  if (editing) return result('editing', '正在编辑 · 尚未发送', true, true)
  if (!handoff) return result('draft', '未发送', false, true)
  if (handoff.status === 'failed' || handoff.status === 'aborted') {
    return result('review', handoff.status === 'failed' ? '处理失败' : '处理已停止', false, true)
  }
  if (handoff.status === 'done') {
    if (handoff.grouped) return result('review', taskIds.length ? '合并处理 · 本轮关联 ' + taskIds.length + ' 张卡' : '合并处理 · 请核对')
    if (handoff.consumedBy && handoff.consumedBy === handoff.turnId && taskIds.length) {
      return result('linked', '本轮已建 ' + taskIds.length + ' 张卡')
    }
    return result('review', record.project ? '已发送 · 未确认本项目建卡' : '已发送 · 未确认建卡')
  }
  if (handoff.turnId) return result('received', '已发送 · 等待结果')
  if (!delivery) return result('unknown', '发送结果待核对')
  return delivery.error ? result('unknown', '未确认发送 · 请在对话重试', true) : result('sending', '正在发送', true)
}
