import { useRef, useState, useSyncExternalStore } from 'react'
import { ArrowUpRight, Search } from 'lucide-react'
import type { CardAction, TaskDetailDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch } from '../../registry/types'
import { uid } from '../../lib/ids'
import { TransportError } from '../../lib/transport'
import './resultAction.css'

type Attempt = {
  commandId: string
  status: 'sending' | 'retry' | 'expired' | 'created'
  task?: WorkItemDto
}

// Scoped to one chat host, not browser storage. One command through network
// failures, SSE refreshes and closing / reopening the same task's drawer.
export function createAttempts() {
  const records = new Map<string, Attempt>()
  const listeners = new Set<() => void>()
  return {
    subscribe(fn: () => void) {
      listeners.add(fn)
      return () => { listeners.delete(fn) }
    },
    read: (key: string) => records.get(key),
    put(key: string, next: Attempt) {
      records.set(key, next)
      listeners.forEach(fn => fn())
    },
  }
}

interface Props {
  item: WorkItemDto
  detail: TaskDetailDto
  action: CardAction
  connected: boolean
  run: NonNullable<ConsoleDispatch['runResultAction']>
  onOpen: (task: WorkItemDto) => void
  onRefresh: () => void
  attempts: ReturnType<typeof createAttempts>
}

export function ResultAction({ item, detail, action, attempts, connected, run, onOpen, onRefresh }: Props) {
  const key = JSON.stringify([item.session_id, item.id, item.iteration, action.id])
  const current = useSyncExternalStore(attempts.subscribe, () => attempts.read(key), () => undefined)
  const [confirming, setConfirming] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  function cancel() {
    setConfirming(false)
    requestAnimationFrame(() => trigger.current?.focus({ preventScroll: true }))
  }
  async function submit() {
    const last = attempts.read(key)
    if (!connected || (last ? last.status !== 'retry' : !confirming)) return
    const commandId = last?.commandId ?? uid('cmd')
    attempts.put(key, { commandId, status: 'sending' })
    setConfirming(false)
    try {
      const task = await run(item, detail, action.id, commandId)
      attempts.put(key, { commandId, status: 'created', task })
    } catch (e) {
      const expired = e instanceof TransportError && [401, 403, 404, 409, 422].includes(e.status)
      attempts.put(key, { commandId, status: expired ? 'expired' : 'retry' })
    }
  }
  return <div className="p2-result" data-result-action="dialog.task.result" role="group" aria-label="研究插件 · 结果操作"
    onKeyDown={e => {
      if (confirming && e.key === 'Escape' && !e.nativeEvent.isComposing) {
        e.preventDefault()
        cancel()
      }
    }}>
    {current?.task ? <>
      <span role="status">已新建研究任务</span>
      <button type="button" data-result-open="" onClick={() => onOpen(current.task!)}>
        查看新任务<ArrowUpRight size={15} aria-hidden />
      </button>
    </> : current?.status === 'sending' ? <span role="status">正在新建研究任务…</span>
      : current?.status === 'expired' ? <>
        <span role="alert">此操作已不可用，请刷新任务详情。</span>
        <button type="button" disabled={!connected} onClick={() => {
          // Refresh hides the slot. Only a fresh matching projection can
          // expose retry again, still using the original idempotency key.
          attempts.put(key, { ...current, status: 'retry' })
          onRefresh()
        }}>刷新详情</button>
      </> : current?.status === 'retry' ? <>
        <span role="alert">尚未确认是否已创建。重试不会重复建单。</span>
        <button type="button" disabled={!connected} data-result-retry="" onClick={submit}>重试</button>
      </> : confirming ? <>
        <p>{action.confirm}</p>
        <button type="button" autoFocus onClick={cancel}>取消</button>
        <button type="button" data-result-confirm="" disabled={!connected} onClick={submit}>确认新建</button>
      </> : <button type="button" ref={trigger} disabled={!connected} onClick={() => setConfirming(true)}>
        <Search size={15} aria-hidden />{action.label}
      </button>}
  </div>
}
