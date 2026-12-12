import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { GitBranch, MessageSquare, SquareTerminal, X } from 'lucide-react'
import type { GateDto, TaskEventDto, WalkerDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { TaskFlow } from './TaskFlow'
import './taskPanel.css'

const Terminal = lazy(async () => ({ default: (await import('./TakeoverPanel')).TakeoverPanel }))
const tabs = [ ['chat', '对话', MessageSquare], ['flow', '流程线', GitBranch], ['terminal', '终端', SquareTerminal] ] as const
type Tab = typeof tabs[number][0]

interface Props {
  gates?: readonly GateDto[]
  item: WorkItemDto
  events: readonly TaskEventDto[]
  workers: readonly WorkerNodeDto[]
  transport: KernelTransport
  connected: boolean
  onClose: () => void
  children: ReactNode
}

/** Keyed by task at the host. Switching views preserves the draft, approval and terminal session. */
export function TaskPanel({ gates = [], item, events, workers, transport, connected, onClose, children }: Props) {
  const [tab, select] = useState<Tab>('chat')
  const [flowOpened, showFlow] = useState(false)
  const [walkers, setWalkers] = useState<readonly WalkerDto[]>([])
  const [target, setTarget] = useState<readonly WalkerDto[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, retry] = useState(0)
  const version = `${item.updated_at}:${item.iteration}:${item.state}:${item.active_job?.job_id}:${item.active_job?.worker_id}`
  useEffect(() => {
    if (!connected) return
    const controller = new AbortController()
    const refresh = () => {
      void transport.fetchWalkers(item.id, controller.signal).then(rows => {
        if (controller.signal.aborted) return
        setWalkers(rows.filter(row => row.takeover_ready && row.worker_id && (!row.readonly_only || row.access === 'readonly')))
        setFailed(false)
      }).catch(() => { if (!controller.signal.aborted) { setWalkers([]); setFailed(true) } })
    }
    refresh()
    window.addEventListener('focus', refresh)
    return () => { controller.abort(); window.removeEventListener('focus', refresh) }
  }, [transport, item.id, version, connected, attempt])
  function openTerminal(rows: readonly WalkerDto[]) {
    setTarget(rows.length === 1 ? rows : target ?? rows)
    select('terminal')
  }
  const visible = tabs.filter(([id]) => id !== 'terminal' || target || (connected && walkers.length))
  return <>
    <div className="task-tabs">
      <div role="tablist" aria-label="任务视图">
        {visible.map(([id, label, Icon], index) => <button key={id} role="tab" id={'tab-' + id}
          aria-selected={tab === id} aria-controls={'panel-' + id} tabIndex={tab === id ? 0 : -1}
          onKeyDown={event => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
            event.preventDefault()
            const next = event.key === 'Home' ? 0 : event.key === 'End' ? visible.length - 1
              : (index + (event.key === 'ArrowLeft' ? -1 : 1) + visible.length) % visible.length
            const button = event.currentTarget.parentElement?.querySelectorAll('button')[next]
            button?.focus(); button?.click()
          }} onClick={() => {
            if (id === 'flow') showFlow(true)
            if (id === 'terminal') openTerminal(walkers)
            else select(id)
          }}>
          <Icon size={14} aria-hidden />{label}
        </button>)}
      </div>
      <button aria-label="关闭任务" onClick={onClose}><X size={16} /></button>
    </div>
    <section className="task-view" id="panel-chat" aria-labelledby="tab-chat" role="tabpanel" hidden={tab !== 'chat'}>{children}</section>
    <section className="task-view" id="panel-flow" aria-labelledby="tab-flow" role="tabpanel" hidden={tab !== 'flow'}>
      {failed && <button className="pivot-warning" onClick={() => retry(n => n + 1)}>节点状态读取失败，重试</button>}
      {flowOpened && <TaskFlow gates={gates} active={tab === 'flow'} item={item} events={events} workers={workers} connected={connected}
        transport={transport} walkers={connected ? walkers : []} onTerminal={row => openTerminal([row])} />}
    </section>
    <section className="task-view" id="panel-terminal" role="tabpanel" aria-label="终端" hidden={tab !== 'terminal'}>
      {target && <Suspense fallback={<p className="pivot-empty">正在载入终端…</p>}>
        <Terminal key={target[0]?.job_id} item={item} walkers={target} transport={transport} onClose={() => { setTarget(null); select('chat') }} />
      </Suspense>}
    </section>
  </>
}
