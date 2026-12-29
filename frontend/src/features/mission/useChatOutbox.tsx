import { useEffect, useMemo, useRef, useState } from 'react'
import type { MessageDto, MessageReceiptDto, MessageSubmissionDto, TaskPriority } from '../../contracts/api'
import { createSubmission } from '../../lib/submissions'
import type { KernelTransport } from '../../lib/transport'
import { inChat, unsettled } from './chatLifecycle'
import { PromptBubble, type PromptPreview } from './PromptBubble'

interface Entry {
  request: MessageSubmissionDto
  preview?: PromptPreview
  receipt?: MessageReceiptDto
  error?: string
}

const labels: Record<MessageReceiptDto['status'], string> = {
  pending: '已排队', processing: '处理中', done: '已完成，正在同步', failed: '处理失败', aborted: '已停止',
}

/** Transient transport state only. Never create a message, turn or timer for an unacknowledged send. */
export function useChatOutbox(messages: readonly MessageDto[], transport: KernelTransport,
  send: (request: MessageSubmissionDto) => Promise<MessageReceiptDto>, mergeHistory: (rows: readonly MessageDto[], taskId?: string) => void,
  connected: boolean, scope: string | null) {
  const [entries, update] = useState<Entry[]>([])
  const [choice, choose] = useState<{ value?: TaskPriority; owner?: string }>({})
  const tails = useRef(new Map<string, Promise<void>>())
  const pending = useRef(new Set<string>())
  const acknowledged = useMemo(() => new Set(messages.filter(m => m.role === 'user').map(m => m.client_message_id)), [messages])
  const outstanding = entries.filter(e => !acknowledged.has(e.request.client_message_id))
  // Selection belongs to this global submission until its own receipt or SSE echo.
  // Retrying an older failed message must not consume a newer draft's choice.
  const owner = choice.owner
  const owned = owner ? entries.find(e => e.request.client_message_id === owner) : undefined
  useEffect(() => {
    if (owner && (acknowledged.has(owner) || owned?.receipt)) {
      choose(current => current.owner === owner ? {} : current)
    }
  }, [owner, acknowledged, owned?.receipt])
  useEffect(() => {
    if (entries.length !== outstanding.length) update(list => list.filter(e => !acknowledged.has(e.request.client_message_id)))
  }, [acknowledged, entries.length, outstanding.length])

  // An acknowledged user row can stay pending when SSE drops the start/end.
  // Read through settlement without resending. Back off; never overlap GETs.
  const processing = messages.some(m => inChat(m, scope) && unsettled(m.status))
  const needsCard = !!scope && (processing || outstanding.some(e => e.receipt && e.request.task_ref === scope))
  const needsSession = (!scope && processing) || outstanding.some(e => e.receipt && (!scope || e.request.task_ref !== scope))
  useEffect(() => {
    if (!connected || (!needsCard && !needsSession)) return
    const controller = new AbortController()
    let delay = 500
    let timer = window.setTimeout(refresh, delay)
    async function read(taskId?: string) {
      try {
        const rows = await transport.fetchMessages(controller.signal, taskId)
        if (!controller.signal.aborted) mergeHistory(rows, taskId)
      } catch { /* A later snapshot may still reconcile this receipt. */ }
    }
    async function refresh() {
      if (needsCard && scope) await read(scope)
      if (needsSession && !controller.signal.aborted) await read()
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, delay = Math.min(30000, delay * 2))
    }
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [needsCard, needsSession, connected, scope, transport, mergeHistory])

  function queue(request: MessageSubmissionDto, preview?: PromptPreview) {
    const id = request.client_message_id
    if (!connected || pending.current.has(id) || acknowledged.has(id)) return
    pending.current.add(id)
    const key = request.task_ref ?? 'global'
    update(list => list.some(e => e.request === request)
      ? list.map(e => e.request === request ? { request, preview: e.preview } : e)
      : [...list, { request, preview }])
    function patch(result: Partial<Entry>) {
      update(list => list.map(e => e.request === request ? { ...e, ...result } : e))
    }
    const current = (tails.current.get(key) ?? Promise.resolve()).then(async () => {
      try { patch({ receipt: await send(request) }) }
      catch (err) { patch({ error: (err instanceof Error && err.message) || '发送失败' }) }
      finally { pending.current.delete(id) }
    })
    tails.current.set(key, current)
    void current.finally(() => { if (tails.current.get(key) === current) tails.current.delete(key) })
  }
  return {
    entries,
    priority: {
      value: choice.value,
      onChange: (value?: TaskPriority) => choose({ value }),
      busy: !!owned && !owned.error,
    },
    submit: async (task: string | null, text: string, handles: readonly string[], model?: string,
      todo?: { prepare(): string; priority?: TaskPriority }, preview?: PromptPreview, executor?: string) => {
      if (!connected) throw new Error('连接中断，草稿保留')
      // An automatic To Do selection means omit priority, never inherit the
      // ordinary draft's one-shot choice or consume it on this request's ACK.
      const submission = createSubmission(text, task, handles, todo ? todo.priority : choice.value)
      const request = !task && todo ? { ...submission, client_message_id: todo.prepare() } : submission
      if (!todo && request.priority !== undefined) choose({ value: request.priority, owner: request.client_message_id })
      queue({
        ...request,
        ...(!task && model !== undefined ? { worker_model: model } : {}),
        ...(!task && executor ? { worker_executor: executor } : {}),
      }, preview)
    },
    render(task: string | null) {
      return outstanding.filter(e => e.request.task_ref === task).map(({ request, error, receipt, preview }) =>
        <div className="outbox" key={request.client_message_id} data-outbox-state={error ? 'error' : receipt ? 'accepted' : 'sending'}>
          <PromptBubble {...preview} body={request.text}>
            <small role="status">{!preview?.titles.length && request.attachments.length > 0 && `${request.attachments.length} 个附件 · `}
              {request.priority !== undefined && `P${request.priority} · `}
              {error || (receipt ? labels[receipt.status] ?? '已接收，等待同步' : '发送中')}
              {error && <><button type="button" disabled={!connected} onClick={() => queue(request)}>重试</button>
                <button type="button" onClick={() => update(list => list.filter(e => e.request !== request))}>移除</button></>}
            </small>
          </PromptBubble>
        </div>)
    },
  }
}
