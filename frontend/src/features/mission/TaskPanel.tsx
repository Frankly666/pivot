import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { AlertTriangle, GitBranch, SquareTerminal, X } from 'lucide-react'
import type { GateDto, TaskEventDto, WalkerDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { TransportError } from '../../lib/transport'
import { isRestrictedCloud } from '../../lib/cloud'
import { canOpenWorkspace, workerKey } from './terminalTarget'
import type { DetailState } from './EventEvidence'
import { TaskFlow } from './TaskFlow'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import { animatePillStretch } from '../../ui/glidingPill'
import './taskPanel.css'

const Terminal = lazy(async () => ({ default: (await import('./TakeoverPanel')).TakeoverPanel }))
const allTabs = [ ['flow', '流程线', GitBranch], ['terminal', '终端', SquareTerminal] ] as const
type Tab = 'chat' | typeof allTabs[number][0]
export type TaskSidePane = Exclude<Tab, 'chat'> | 'diff' | null

interface Props {
  detailState?: DetailState
  paused?: boolean
  gates?: readonly GateDto[]
  item: WorkItemDto
  events: readonly TaskEventDto[]
  workers: readonly WorkerNodeDto[]
  transport: KernelTransport
  connected: boolean
  onClose: () => void
  brief?: ReactNode
  notice?: ReactNode
  gitPreview?: ReactNode
  chatOverlay?: ReactNode
  chatBlocked?: boolean
  sidePane?: TaskSidePane
  onSidePane?: (side: TaskSidePane) => void
  children: ReactNode
}

/** Keyed by task at the host. Switching views preserves the draft, approval and terminal session. */
export function TaskPanel({ gates = [], item, detailState, paused, events, workers, transport, connected, onClose, brief, notice, gitPreview, chatOverlay, chatBlocked = false, sidePane = null, onSidePane, children }: Props) {
  const tabs = isRestrictedCloud() ? allTabs.slice(0, 1) : allTabs
  const tab = sidePane ?? 'chat'
  const header = useRef<HTMLDivElement>(null)
  const tabBar = useRef<HTMLDivElement>(null)
  const tabPillRef = useRef<HTMLSpanElement>(null)
  const [tabPill, setTabPill] = useState<{ x: number; w: number; active: boolean; instant: boolean }>({ x: 0, w: 0, active: false, instant: true })
  const prevTabActive = useRef(false)
  const prevTabBox = useRef<{ x: number; w: number } | null>(null)
  const [flowOpened, showFlow] = useState(false)
  const [walkers, setWalkers] = useState<readonly WalkerDto[]>([])
  const [target, setTarget] = useState<{ key?: string } | null>(null)
  const [failed, setFailed] = useState('')
  const [unavailable, setUnavailable] = useState('')
  const [loading, setLoading] = useState(true)
  const loadedRef = useRef(false)
  const [attempt, retry] = useState(0)
  const lastJobEvent = [...events].reverse().find(event =>
    event.kind === 'completed' || event.kind === 'terminal_failure' || event.kind === 'transient_error',
  )?.id ?? ''
  const version = `${item.iteration}:${item.state}:${item.active_job?.job_id}:${item.active_job?.worker_id}:${item.active_job?.job_state}:${lastJobEvent}`
  useEffect(() => {
    if (!connected || isRestrictedCloud()) return
    const controller = new AbortController()
    let latest = 0
    const refresh = () => {
      const request = ++latest
      if (!loadedRef.current) setLoading(true)
      void transport.fetchWalkers(item.id, controller.signal).then(rows => {
        if (controller.signal.aborted || request !== latest) return
        loadedRef.current = true
        setWalkers(prev => JSON.stringify(prev) === JSON.stringify(rows) ? prev : rows)
        setFailed('')
        setUnavailable('')
        setLoading(false)
      }).catch(cause => {
        if (controller.signal.aborted || request !== latest) return
        loadedRef.current = true
        setWalkers([])
        if (cause instanceof TransportError && cause.status === 404) {
          setFailed('')
          setUnavailable('当前环境未启用在线终端')
        } else {
          setUnavailable('')
          setFailed(cause instanceof TransportError && [401, 403].includes(cause.status)
            ? '仅主人会话可查看工作机' : '节点状态读取失败')
        }
        setLoading(false)
      })
    }
    refresh()
    window.addEventListener('focus', refresh)
    return () => { controller.abort(); window.removeEventListener('focus', refresh) }
  }, [transport, item.id, version, connected, attempt])
  useLayoutEffect(() => {
    const group = tabBar.current
    if (!group) return
    const activeTab = tab === 'flow' || tab === 'terminal' ? tab : null
    const measure = (instant: boolean) => {
      if (!activeTab) {
        prevTabActive.current = false
        prevTabBox.current = null
        setTabPill(prev => prev.active ? { ...prev, active: false } : prev)
        return
      }
      const btn = group.querySelector<HTMLButtonElement>('#tab-' + activeTab)
      if (!btn) return
      const x = btn.offsetLeft
      const w = btn.offsetWidth
      if (w <= 0) return
      const wasActive = prevTabActive.current
      const prev = prevTabBox.current
      prevTabActive.current = true
      prevTabBox.current = { x, w }
      const snap = instant || !wasActive
      if (!snap && prev && Math.abs(prev.x - x) > 2) {
        animatePillStretch(tabPillRef.current, { x: prev.x, y: 0, w: prev.w, h: btn.offsetHeight }, { x, y: 0, w, h: btn.offsetHeight }, true)
      }
      setTabPill(p => p.x === x && p.w === w && p.active && p.instant === snap ? p : { x, w, active: true, instant: snap })
    }
    measure(false)
    if (typeof ResizeObserver === 'undefined' || !activeTab) return
    const ro = new ResizeObserver(() => measure(true))
    ro.observe(group)
    return () => { ro.disconnect() }
  }, [tab, tabs.length])
  function select(id: Tab) {
    if (id !== tab) {
      const details = header.current?.querySelector<HTMLDetailsElement>('.pivot-brief')
      if (details) details.open = false
      onSidePane?.(id === 'chat' ? null : id)
    }
  }
  function focusTab(id: Tab) {
    tabBar.current?.querySelector<HTMLButtonElement>('#tab-' + id)?.focus({ preventScroll: true })
  }
  function openTerminal(row?: WalkerDto) {
    // Pass an identity, never a snapshot of available nodes. Keep an open
    // terminal mounted across tabs; a flow jump must not replace a live CLI.
    if (!target || row) {
      setTarget({ key: row ? workerKey(row) : undefined })
      if (connected) retry(n => n + 1)
    }
    select('terminal')
    focusTab('terminal')
  }
  return <>
    <div className="task-drawer-main">
    <div ref={header} className="task-header" data-has-brief={brief ? '' : undefined}>
      {brief}
      <div className="task-tabs">
        <div
          ref={tabBar}
          className="task-tabs__group"
          role="group"
          aria-label="任务视图"
          data-has-indicator={tabPill.w > 0 ? 'true' : undefined}
        >
          <span
            ref={tabPillRef}
            className="task-tabs__indicator"
            aria-hidden="true"
            data-active={tabPill.active ? 'true' : undefined}
            data-instant={tabPill.instant ? 'true' : undefined}
            style={{ '--tab-x': `${tabPill.x}px`, '--tab-w': `${tabPill.w}px` } as CSSProperties}
          />
          {tabs.map(([id, label, Icon], index) => <button key={id} type="button" id={'tab-' + id}
            className="task-tab"
            data-task-view="" data-selected={tab === id}
            title={label} aria-label={label}
            aria-expanded={tab === id} aria-controls={'panel-' + id}
            onKeyDown={event => {
              if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
              event.preventDefault()
              const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
                : (index + (event.key === 'ArrowLeft' ? -1 : 1) + tabs.length) % tabs.length
              const button = event.currentTarget.parentElement?.querySelectorAll('button')[next]
              button?.focus(); button?.click()
            }} onClick={() => {
              if (id === tab) {
                select('chat')
                return
              }
              if (id === 'flow') showFlow(true)
              if (id === 'terminal') openTerminal()
              else select(id)
            }}>
            <Icon size={16} aria-hidden /><span>{label}</span>
          </button>)}
        </div>
        <button type="button" className="task-close" aria-label="关闭任务" title="关闭任务" onClick={onClose}><X size={16} aria-hidden /></button>
      </div>
    </div>
    {notice}
    {failed && tab === 'terminal' && <div role="alert" className="task-nodes-warning">
      <AlertTriangle size={16} aria-hidden />
      <span className="task-nodes-warning__text">{failed}</span>
      <button type="button" onClick={() => { focusTab(tab); retry(n => n + 1) }}>重试</button>
    </div>}
    <section className="task-view" id="panel-chat" aria-label="任务对话" data-chat-blocked={chatBlocked || undefined} data-gate-paused={chatOverlay && !chatBlocked ? 'true' : undefined}>
      <div className="task-chat-frame" inert={chatBlocked || undefined}>{children}</div>
      {chatOverlay}
    </section>
    </div>
    <div className="task-drawer-side" hidden={!sidePane} data-task-drawer-side={sidePane ?? undefined}>
    <span className="task-drawer-short-note" role="status">{sidePane === 'flow' ? '流程线' : sidePane === 'diff' ? '改动预览' : '终端'} · 收起键盘后可继续查看</span>
    <section className="task-view" id="panel-flow" aria-labelledby="tab-flow" hidden={tab !== 'flow'} inert={tab !== 'flow'}>
      {flowOpened && <TaskFlow gates={gates} detailState={detailState} paused={paused} active={tab === 'flow'} item={item} events={events} workers={workers} connected={connected}
        transport={transport} walkers={connected && (walkers.length > 0 || !loading) ? walkers.filter(canOpenWorkspace) : []} onTerminal={openTerminal} />}
    </section>
    {gitPreview && sidePane === 'diff' && <section className="task-view" id="panel-git" aria-label="改动预览">{gitPreview}</section>}
    <section className="task-view" id="panel-terminal" aria-labelledby="tab-terminal" hidden={tab !== 'terminal'} inert={tab !== 'terminal'}>
      {target ? <Suspense fallback={<SurfacePlaceholder variant="compact" label="正在载入终端…" className="pivot-empty" />}>
        <Terminal key={item.id} item={item} walkers={walkers} requested={target} events={events}
          connected={connected} visible={tab === 'terminal'} loading={loading} failed={!!failed}
          unavailable={unavailable || undefined} transport={transport}
          onRefresh={() => retry(n => n + 1)} onClose={() => { setTarget(null); select('chat'); focusTab('terminal') }} />
      </Suspense> : <div className="pivot-empty" role="status">
        <p>请选择终端视图后再连接工作机。</p>
        <button type="button" className="pivot-btn" onClick={() => openTerminal()}>重新读取工作机</button>
      </div>}
    </section>
    </div>
  </>
}
