import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Check, ChevronRight, Copy, Monitor, RefreshCw, X } from 'lucide-react'
import type { TaskEventDto, TerminalSessionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { eventLabel, formatClock } from '../../lib/labels'
import { TransportError, type KernelTransport } from '../../lib/transport'
import { XtermHost } from './XtermHost'
import {
  canOpenWorkspace, executorName, shortJobId, terminalTarget, walkerParentLabel, walkerTitle, workerActivity, workerKey, workerState,
  type TerminalMode, type TerminalTarget,
} from './terminalTarget'
import './terminal.css'

export interface TakeoverPanelProps {
  readonly item: WorkItemDto
  readonly walkers: readonly WalkerDto[]
  readonly transport: KernelTransport
  readonly requested?: { key?: string }
  readonly events?: readonly TaskEventDto[]
  readonly visible?: boolean
  readonly loading?: boolean
  readonly failed?: boolean
  readonly unavailable?: string
  readonly connected?: boolean
  readonly onRefresh?: () => void
  readonly onClose: () => void
}

interface Connection {
  readonly session: TerminalSessionDto
  readonly target: TerminalTarget
  readonly worker: WalkerDto
}

function JobActivity({ events, walker }: { events: readonly TaskEventDto[]; walker: WalkerDto }) {
  const rows = workerActivity(events, walker)
  return <section data-terminal-activity="" aria-label="本作业执行记录">
    <h4>本作业执行记录</h4>
    {!rows.length && <p>还没有该作业的执行记录。</p>}
    {rows.slice(-4).reverse().map(event => <div key={event.id}>
      <time dateTime={event.occurred_at}>{formatClock(event.occurred_at)}</time>
      <span>{event.summary.trim() || eventLabel(event.kind)}</span>
    </div>)}
    {rows.length > 4 && <p>显示最近 4 条，完整记录见流程线。</p>}
  </section>
}

function TerminalHelp({ row, item }: { row: WalkerDto; item: WorkItemDto }) {
  if (!canOpenWorkspace(row)) return <p>{row.reason || '当前作业暂不支持交互接入。'}</p>
  if (['leased', 'blocked'].includes(row.state)) return <p>当前命令行不支持实时接入。这里只显示该作业的执行记录，不会中断任务。</p>
  if (terminalTarget(item, row, 'resume')) {
    return <p>{row.access === 'readonly'
      ? '将在下方终端直接打开该作业的只读 Claude Code 会话，继续查看或追问。'
      : '将核对该作业的 Claude Code 会话。若原会话不存在，不会另开终端。'}</p>
  }
  if (row.executor !== 'claude-code') return <p>{executorName(row)} 暂不支持恢复原对话。</p>
  if (row.readonly_only && row.access !== 'readonly') return <p>当前任务权限不支持恢复原对话。</p>
  return <p>仅能尝试恢复当前轮次已正常结束的 Claude Code 对话。</p>
}

function openFailure(cause: unknown, mode: TerminalMode) {
  if (cause instanceof TransportError) {
    if (cause.status === 401) return '请使用主人会话连接工作机'
    if ([403, 404, 409, 429].includes(cause.status)) return cause.message
  }
  return mode === 'resume' ? '无法确认原会话，请刷新工作机状态后重试' : '无法打开工作区，请刷新后重试'
}

export function TakeoverPanel({
  item, walkers, transport, requested, events = [], loading, failed, unavailable, connected = true, visible = true, onRefresh, onClose,
}: TakeoverPanelProps) {
  const [selection, choose] = useState(requested?.key)
  const [live, setLive] = useState<Connection | null>(null)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('未连接')
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState<'pause' | 'view' | null>(null)
  const actions = useRef<HTMLDivElement>(null)
  const cancelButton = useRef<HTMLButtonElement>(null)
  const [note, edit] = useState('')
  const [copiedPath, markCopied] = useState('')
  const sessionRef = useRef<TerminalSessionDto | null>(null)
  const generation = useRef(0)
  const pending = useRef(false)
  const active = walkers.find(row => row.job_id === item.active_job?.job_id && row.worker_id === item.active_job?.worker_id)
  const preferred = active ?? walkers.find(canOpenWorkspace) ?? walkers[0]
  const walker = live?.worker ?? (selection ? walkers.find(row => workerKey(row) === selection) : preferred)
  const canConnect = visible && connected && !loading && !failed && !unavailable && !busy
  const path = walker?.workspace_path
  const copied = copiedPath === path
  const mode = live?.target.mode
  const headerStatus = !live && unavailable
    ? '暂不可用'
    : !live && !connected
      ? '已离线'
      : !live && loading && walkers.length === 0
        ? '刷新中…'
        : !live && walker && !canOpenWorkspace(walker)
          ? (['leased', 'blocked'].includes(walker.state) ? '运行中 · 仅查看记录' : '暂不可接入')
          : status

  function returnToList() {
    generation.current++
    pending.current = false
    const activeSession = sessionRef.current
    sessionRef.current = null
    setLive(null)
    setBusy(false)
    setConfirm(null)
    setError('')
    setStatus('未连接')
    if (activeSession) void transport.closeTerminal(activeSession.terminal_id).catch(() => undefined)
    onRefresh?.()
  }

  useEffect(() => {
    if (pending.current || sessionRef.current) return
    choose(requested?.key)
    setConfirm(null)
    setError('')
  }, [requested])
  useEffect(() => {
    if (!loading && !selection && preferred) choose(workerKey(preferred))
  }, [loading, selection, preferred])
  useEffect(() => {
    if (!visible || !connected || failed || !walker || (confirm && !terminalTarget(item, walker, confirm))) setConfirm(null)
    // Losing the current scope cancels a preflight. A late ticket is closed,
    // never attached in a hidden tab. Already-open sessions survive tab changes.
    if ((!visible || !connected) && pending.current && !sessionRef.current) {
      generation.current++
      pending.current = false
      setBusy(false)
      setStatus('未连接')
    }
  }, [visible, connected, failed, walker, item, confirm])
  useEffect(() => () => {
    generation.current++
    const active = sessionRef.current
    sessionRef.current = null
    if (active) void transport.closeTerminal(active.terminal_id).catch(() => undefined)
  }, [transport])
  useEffect(() => {
    if (!copiedPath) return
    const timer = window.setTimeout(() => markCopied(''), 2000)
    return () => window.clearTimeout(timer)
  }, [copiedPath])

  useEffect(() => {
    if (confirm) cancelButton.current?.focus()
  }, [confirm])
  function cancelPrompt() {
    setConfirm(null)
    requestAnimationFrame(() => actions.current?.querySelector<HTMLButtonElement>(
      '[data-terminal-action="' + confirm + '"]',
    )?.focus())
  }

  async function copyPath(path: string) {
    try {
      await navigator.clipboard.writeText(path)
      markCopied(path)
      setError(last => last === '无法复制路径' ? '' : last)
    } catch { markCopied(''); setError('无法复制路径') }
  }

  async function handBack() {
    const session = sessionRef.current
    if (!session || mode !== 'pause' || pending.current) return
    pending.current = true
    setBusy(true)
    try {
      const receipt = await transport.returnTerminal(session.terminal_id, note)
      if (receipt.returned) { sessionRef.current = null; onClose() }
      else setError('未收到交还确认，请核对执行节点状态')
    } catch { setError('未收到交还确认，请核对执行节点状态') }
    finally { pending.current = false; setBusy(false) }
  }

  async function connect(action: TerminalMode) {
    if (!canConnect || pending.current || sessionRef.current || !walker || !terminalTarget(item, walker, action)) return
    pending.current = true
    const current = ++generation.current
    setBusy(true); setError(''); setConfirm(null); setStatus('正在核对工作机')
    try {
      // A picker may stay open across a new lease. Re-read this task's roster
      // and require the exact job, worker, iteration, executor and access.
      const rows = await transport.fetchWalkers(item.id)
      if (current !== generation.current) return
      const fresh = rows.find(row => workerKey(row) === workerKey(walker))
      const target = fresh && terminalTarget(item, fresh, action)
      if (!fresh || !target || fresh.access !== walker.access || fresh.readonly_only !== walker.readonly_only ||
        fresh.workspace_path !== walker.workspace_path || fresh.state !== walker.state) {
        setError('工作机或作业状态已变化，请重新选择')
        setStatus('未连接')
        onRefresh?.()
        return
      }
      setStatus(action === 'resume' ? '正在核对原会话' : '正在打开工作区')
      const opened = await transport.openTerminal(item.id, target)
      if (generation.current !== current) {
        await transport.closeTerminal(opened.terminal_id)
        return
      }
      sessionRef.current = opened
      setLive({ session: opened, target, worker: fresh })
    } catch (cause) {
      if (current !== generation.current) return
      setStatus('未连接')
      setError(openFailure(cause, action))
    } finally {
      if (generation.current === current) { pending.current = false; setBusy(false) }
    }
  }

  const restore = walker && terminalTarget(item, walker, 'resume')
  const pause = walker && terminalTarget(item, walker, 'pause')
  const liveRows = walkers.filter(row => row.state !== 'dead')
  const deadRows = walkers.filter(row => row.state === 'dead')
  const primaryRows = liveRows.length ? liveRows : walkers
  const renderOption = (row: WalkerDto) => {
    const key = workerKey(row)
    const title = walkerTitle(row)
    const node = row.worker_name || row.worker_id || '未分配工作机'
    const parent = walkerParentLabel(row, walkers)
    return <label key={key} data-terminal-worker="" data-selectable={canOpenWorkspace(row)}>
      <Monitor size={17} aria-hidden />
      <span><strong>{title}</strong>
        <small>{title !== node ? `${node} · ` : ''}{executorName(row)} · 第 {row.iteration} 轮 · {workerState(row)} · #{shortJobId(row.job_id)}</small>
        {parent && <small className="terminal-meta-line">接力自：{parent}</small>}
        {row.goal_hint && <small className="terminal-meta-line">{row.goal_hint}</small>}</span>
      <input type="radio" name={'terminal-worker-' + item.id} checked={!!walker && workerKey(walker) === key}
        disabled={busy} onChange={() => { choose(key); setError(''); setConfirm(null) }} />
    </label>
  }
  return <section className="worker-shell" data-takeover-panel="" aria-label="工作机接管">
    <header>
      <span className="terminal-dot" data-live={status === '已连接'} />
      <strong>{live ? walkerTitle(live.worker) : walker ? walkerTitle(walker) : '选择会话'}</strong>
      <small role="status">{live && (mode === 'resume' ? 'Claude Code · ' : mode === 'pause' ? '工作区接管 · ' : '独立工作区 · ')}
        {headerStatus}</small>
      {path && <button type="button" className="terminal-copy" title={path} aria-label={`${copied ? '已复制工作区路径' : '复制工作区路径'}，${path}`} onClick={() => void copyPath(path)}>
        <span>{path}</span>{copied ? <Check size={15} aria-hidden /> : <Copy size={13} aria-hidden />}</button>}
      {mode === 'pause' && <><input aria-label="交还说明" placeholder="说明（选填）" maxLength={200} value={note} onChange={e => edit(e.target.value)} />
        <button type="button" className="terminal-return" disabled={busy || status !== '已连接'} onClick={() => void handBack()}>交还继续</button></>}
      <div className="terminal-header-actions">
        {live && <button type="button" className="terminal-back" onClick={returnToList}><ArrowLeft size={13} aria-hidden />返回列表</button>}
        <button type="button" className="terminal-leave" onClick={onClose} title={live ? '关闭终端并返回对话' : '返回对话'}>
          {live ? <X size={14} aria-hidden /> : <ArrowLeft size={13} aria-hidden />}
          <span>{live ? '关闭终端' : '返回'}</span>
        </button>
      </div>
    </header>
    {error && <p role="alert">{error}</p>}
    {live && requested?.key && requested.key !== workerKey(live.worker) && <p role="status">仍连接原工作机，切换前请先返回列表。</p>}
    {live ? <XtermHost session={live.session} transport={transport} taskId={item.id}
      target={live.target} sessionRef={sessionRef} onStatus={setStatus} /> :
      <div className="terminal-chooser">
        <div className="terminal-section-heading"><h3>当前任务 · 第 {item.iteration} 轮</h3>
          {onRefresh && !unavailable && <button type="button" disabled={!canConnect} aria-label="刷新工作机" onClick={onRefresh}><RefreshCw size={15} aria-hidden />刷新</button>}
        </div>
        {unavailable && <p role="status">{unavailable}</p>}
        {!unavailable && failed && <p role="alert">工作机状态读取失败，请点击“刷新”重试。</p>}
        {!unavailable && !failed && loading && walkers.length === 0 && <p role="status">正在读取工作机状态…</p>}
        {!connected && <p>连接中断，恢复后可重新核对工作机。</p>}
        {connected && !unavailable && !failed && !(loading && walkers.length === 0) && !walkers.some(row => row.takeover_ready) && <p>该任务暂无可接管的工作机</p>}
        {walkers.length > 0 && <div className="terminal-options" role="radiogroup" aria-label="选择执行节点">
          {primaryRows.map(renderOption)}
          {liveRows.length > 0 && deadRows.length > 0 && <details className="terminal-superseded">
            <summary>已替代的历史重试（{deadRows.length}）</summary>
            <div className="terminal-options">{deadRows.map(renderOption)}</div>
          </details>}
        </div>}
        {!walker && selection && !loading && !failed && connected && <p role="status">原工作机已不在此任务中，请重新选择。</p>}
        {walker && <div key={workerKey(walker)} ref={actions} className="terminal-actions">
          <TerminalHelp row={walker} item={item} />
          {restore && <button type="button" className="terminal-resume" data-terminal-action="resume" disabled={!canConnect}
            onClick={() => void connect('resume')}>尝试恢复原会话</button>}
          <JobActivity events={events} walker={walker} />
          {canOpenWorkspace(walker) && walker.shell_ready !== false && <details data-terminal-workspace="" onToggle={event => { if (!event.currentTarget.open) setConfirm(null) }}>
            <summary>其他工作区操作<ChevronRight size={16} aria-hidden /></summary>
            <p>打开与该任务相同工作区的交互会话，独立于原 CLI 对话。{walker.access === 'readonly' ? '只读权限。' : '按任务权限运行。'}</p>
            {confirm ? <div className="terminal-confirm" role="group" aria-label="确认工作区操作"
              onKeyDown={event => {
                if (event.key !== 'Escape' || event.nativeEvent.isComposing) return
                event.preventDefault()
                event.stopPropagation()
                cancelPrompt()
              }}>
              <p role="status">{confirm === 'pause' ? '将暂停该作业并打开独立终端。请在完成后交还。' : '将另开工作区终端，不会进入原会话或暂停作业。'}</p>
              <button ref={cancelButton} type="button" onClick={cancelPrompt}>取消</button>
              <button type="button" disabled={!canConnect} onClick={() => void connect(confirm)}>{confirm === 'pause' ? '确认暂停接管' : '确认打开工作区'}</button>
            </div> : <div className="terminal-workspace-actions">
              <button type="button" data-terminal-action="view" disabled={!canConnect} onClick={() => setConfirm('view')}>打开独立终端</button>
              {pause && <button type="button" data-terminal-action="pause" disabled={!canConnect} onClick={() => setConfirm('pause')}>暂停接管</button>}
            </div>}
          </details>}
        </div>}
      </div>}
  </section>
}
