import { useEffect, useMemo, useRef, useState } from 'react'
import type { MessageDto, MessageSubmissionDto } from '../../contracts/api'
import { createSubmission } from '../../lib/submissions'
import type { KernelTransport } from '../../lib/transport'

interface Entry {
  request: MessageSubmissionDto
  accepted?: boolean
  error?: string
}

/** Transient transport state only. Never create a message, turn or timer for an unacknowledged send. */
export function useChatOutbox(messages: readonly MessageDto[], transport: KernelTransport,
  send: (request: MessageSubmissionDto) => Promise<unknown>, mergeHistory: (rows: readonly MessageDto[]) => void) {
  const [entries, update] = useState<Entry[]>([])
  const tails = useRef(new Map<string, Promise<void>>())
  const outstanding = useMemo(() => {
    if (!entries.length) return entries
    const ids = new Set(messages.filter(m => m.role === 'user').map(m => m.client_message_id))
    return entries.filter(e => !ids.has(e.request.client_message_id))
  }, [entries, messages])
  useEffect(() => {
    if (entries.length !== outstanding.length) update(outstanding)
  }, [entries, outstanding])
  // A receipt can precede or outlive its SSE echo. Reconcile without sending again.
  const waiting = outstanding.some(e => e.accepted)
  useEffect(() => {
    if (!waiting) return
    const controller = new AbortController()
    let delay = 1200
    let timer = window.setTimeout(refresh, delay)
    async function refresh() {
      try {
        const rows = await transport.fetchMessages(controller.signal)
        if (!controller.signal.aborted) mergeHistory(rows)
      } catch { /* A later snapshot may still reconcile this receipt. */ }
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, delay = Math.min(30000, delay * 2))
    }
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [waiting, transport, mergeHistory])

  function queue(request: MessageSubmissionDto) {
    const key = request.task_ref ?? 'global'
    const remove = (list: Entry[]) => list.filter(e => e.request !== request)
    update(list => [...remove(list), { request }])
    function patch(result: Partial<Entry>) {
      update(list => list.map(e => e.request === request ? { request, ...result } : e))
    }
    const current = (tails.current.get(key) ?? Promise.resolve()).then(async () => {
      try { await send(request); patch({ accepted: true }) }
      catch (err) { patch({ error: err instanceof Error ? err.message : '发送失败' }) }
    })
    tails.current.set(key, current)
    void current.finally(() => { if (tails.current.get(key) === current) tails.current.delete(key) })
  }
  return {
    submit: async (task: string | null, text: string, handles: readonly string[], model?: string) =>
      queue({ ...createSubmission(text, task, handles), ...(!task && model !== undefined ? { worker_model: model } : {}) }),
    render(task: string | null) {
      return outstanding.filter(e => e.request.task_ref === task).map(({ request, error, accepted }) =>
        <div className="outbox" key={request.client_message_id}>
          <p>{request.text}</p>
          <small role="status">{request.attachments.length > 0 && `${request.attachments.length} 个附件 · `}
            {error || (accepted ? '待处理' : '发送中')}
            {error && <><button onClick={() => queue(request)}>重试</button>
              <button onClick={() => update(list => list.filter(e => e.request !== request))}>移除</button></>}
          </small>
        </div>)
    },
  }
}
