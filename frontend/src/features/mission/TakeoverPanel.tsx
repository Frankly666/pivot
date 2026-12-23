import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ChevronRight, RefreshCw, SquareTerminal, X } from 'lucide-react'
import type { TaskEventDto, TerminalSessionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { TransportError, type KernelTransport } from '../../lib/transport'
import { CopyPathButton, JobActivity, TakeoverSessionCard, TerminalHelp } from './TakeoverSessionCard'
import { XtermHost } from './XtermHost'
import {
  canOpenWorkspace, executorName, isActiveWalker, isAgentSession, terminalTarget, walkerTitle, workerKey,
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
  const sessionRows = walkers.filter(isAgentSession)
  const hiddenCount = walkers.length - sessionRows.length
  const active = sessionRows.find(row => row.job_id === item.active_job?.job_id && row.worker_id === item.active_job?.worker_id)
  const preferred = active ?? sessionRows.find(row => !!terminalTarget(item, row, 'resume')) ?? sessionRows.find(canOpenWorkspace) ?? sessionRows[0]
  const walker = live?.worker ?? (selection ? sessionRows.find(row => workerKey(row) === selection) ?? preferred : preferred)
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
          ? (isActiveWalker(walker) ? '运行中 · 仅查看记录' : '暂不可接入')
          : status
  const fallbackReason = sessionRows.length === 0 ? walkers.find(row => row.reason)?.reason : undefined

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

  async function connect(action: TerminalMode, targetRow: WalkerDto | undefined = walker) {
    if (!canConnect || pending.current || sessionRef.current || !targetRow || !terminalTarget(item, targetRow, action)) return
    choose(workerKey(targetRow))
    pending.current = true
    const current = ++generation.current
    setBusy(true); setError(''); setConfirm(null); setStatus('正在核对工作机')
    try {
      // A picker may stay open across a new lease. Re-read this task's roster
      // and require the exact job, worker, iteration, executor and access.
      const rows = await transport.fetchWalkers(item.id)
      if (current !== generation.current) return
      const fresh = rows.find(row => workerKey(row) === workerKey(targetRow))
      const target = fresh && terminalTarget(item, fresh, action)
      if (!fresh || !target || fresh.access !== targetRow.access || fresh.readonly_only !== targetRow.readonly_only ||
        fresh.workspace_path !== targetRow.workspace_path || fresh.state !== targetRow.state) {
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

  const pause = walker && terminalTarget(item, walker, 'pause')
  return <section className="worker-shell" data-takeover-panel="" aria-label="工作机接管">
    <header>
      <span className="terminal-dot" data-live={live ? status === '已连接' : !!active} />
      <strong>{live ? walkerTitle(live.worker) : 'Agent 会话'}</strong>
      {!live && sessionRows.length > 0 && <span className="terminal-count">{sessionRows.length}</span>}
      {live ? (
        <small role="status">{mode === 'resume' ? `${executorName(live.worker)} · ` : mode === 'pause' ? '工作区接管 · ' : '独立工作区 · '}{headerStatus}</small>
      ) : (
        headerStatus !== '未连接' && <small role="status">{headerStatus}</small>
      )}
      {live && path && <CopyPathButton path={path} copied={copied} onCopy={(value) => void copyPath(value)} />}
      {mode === 'pause' && <><input aria-label="交还说明" placeholder="说明（选填）" maxLength={200} value={note} onChange={e => edit(e.target.value)} />
        <button type="button" className="terminal-return" disabled={busy || status !== '已连接'} onClick={() => void handBack()}>交还继续</button></>}
      <div className="terminal-header-actions">
        {!live && onRefresh && !unavailable && (
          <button type="button" className="terminal-refresh terminal-ghost-btn" disabled={!canConnect} aria-label="刷新工作机" title="刷新" onClick={onRefresh}>
            <RefreshCw size={14} aria-hidden />
          </button>
        )}
        {live && <button type="button" className="terminal-back terminal-ghost-btn" onClick={returnToList}><ArrowLeft size={13} aria-hidden />返回列表</button>}
        <button type="button" className="terminal-leave terminal-ghost-btn" onClick={onClose} title={live ? '关闭终端并返回对话' : '返回对话'}>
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
        {unavailable && <p className="terminal-banner" role="status">{unavailable}</p>}
        {!unavailable && failed && <p role="alert">工作机状态读取失败，请点击“刷新”重试。</p>}
        {!unavailable && !failed && loading && walkers.length === 0 && <p role="status">正在读取工作机状态…</p>}
        {!connected && <p className="terminal-banner">连接中断，恢复后可重新核对工作机。</p>}
        {connected && !unavailable && !failed && !(loading && walkers.length === 0) && sessionRows.length === 0 && (
          <div className="terminal-empty">
            <SquareTerminal size={18} aria-hidden />
            <strong>暂无运行中或已启动的 Agent 会话</strong>
            <p>{fallbackReason || '执行节点实际启动 Agent 后，对应会话会出现在这里。'}</p>
          </div>
        )}
        {sessionRows.length > 0 && <div className="terminal-sessions" role="group" aria-label="选择执行节点">
          {sessionRows.map((row) => (
            <TakeoverSessionCard
              key={workerKey(row)}
              item={item}
              row={row}
              peers={sessionRows}
              selected={!!walker && workerKey(walker) === workerKey(row)}
              busy={busy}
              canConnect={canConnect}
              onSelect={(key) => { choose(key); setError(''); setConfirm(null) }}
              onOpenResume={(targetRow) => void connect('resume', targetRow)}
            />
          ))}
        </div>}
        {walker && <div key={workerKey(walker)} ref={actions} className="terminal-detail">
          <div className="terminal-detail-head">
            <div className="terminal-detail-note">
              {walker.goal_hint && <p className="terminal-goal-hint">{walker.goal_hint}</p>}
              <TerminalHelp row={walker} item={item} />
            </div>
            {path && <CopyPathButton path={path} copied={copied} onCopy={(value) => void copyPath(value)} />}
          </div>
          <JobActivity events={events} walker={walker} />
          {canOpenWorkspace(walker) && walker.shell_ready !== false && <details data-terminal-workspace="" onToggle={event => { if (!event.currentTarget.open) setConfirm(null) }}>
            <summary>其他工作区操作<ChevronRight size={15} aria-hidden /></summary>
            <p>打开与该任务相同工作区的交互会话，独立于原 CLI 对话。{walker.access === 'readonly' ? '只读权限。' : '按任务权限运行。'}</p>
            {confirm ? <div className="terminal-confirm" role="group" aria-label="确认工作区操作"
              onKeyDown={event => {
                if (event.key !== 'Escape' || event.nativeEvent.isComposing) return
                event.preventDefault()
                event.stopPropagation()
                cancelPrompt()
              }}>
              <p role="status">{confirm === 'pause' ? '将暂停该作业并打开独立终端。请在完成后交还。' : '将另开工作区终端，不会进入原会话或暂停作业。'}</p>
              <button ref={cancelButton} type="button" className="terminal-secondary-btn" onClick={cancelPrompt}>取消</button>
              <button type="button" className="terminal-secondary-btn is-danger" disabled={!canConnect} onClick={() => void connect(confirm)}>{confirm === 'pause' ? '确认暂停接管' : '确认打开工作区'}</button>
            </div> : <div className="terminal-workspace-actions">
              <button type="button" className="terminal-secondary-btn" data-terminal-action="view" disabled={!canConnect} onClick={() => setConfirm('view')}>打开独立终端</button>
              {pause && <button type="button" className="terminal-secondary-btn is-danger" data-terminal-action="pause" disabled={!canConnect} onClick={() => setConfirm('pause')}>暂停接管</button>}
            </div>}
          </details>}
        </div>}
        {hiddenCount > 0 && <p className="terminal-filtered-note">已隐藏 {hiddenCount} 条未启动或已替代记录，详情见流程线</p>}
      </div>}
  </section>
}
