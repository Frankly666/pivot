import { useEffect, useRef, useState } from 'react'
import { Copy, SquareTerminal, Unplug } from 'lucide-react'
import type { TerminalSessionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { XtermHost } from './XtermHost'
import './terminal.css'

export interface TakeoverPanelProps {
  readonly item: WorkItemDto
  readonly walkers: readonly WalkerDto[]
  readonly transport: KernelTransport
  readonly onClose: () => void
}

export function TakeoverPanel({ item, walkers, transport, onClose }: TakeoverPanelProps) {
  const [walker, choose] = useState<WalkerDto | undefined>(walkers[0])
  const [session, setSession] = useState<TerminalSessionDto | null>(null)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('未连接')
  const [busy, setBusy] = useState(false)
  const sessionRef = useRef<TerminalSessionDto | null>(null)
  const generation = useRef(0)
  useEffect(() => () => {
    generation.current++
    const active = sessionRef.current
    sessionRef.current = null
    if (active) void transport.closeTerminal(active.terminal_id).catch(() => undefined)
  }, [transport])

  const [paused, setPaused] = useState(false)
  const [note, edit] = useState('')
  async function handBack() {
    if (!session || busy) return
    setBusy(true)
    try {
      const receipt = await transport.returnTerminal(session.terminal_id, note)
      if (receipt.returned) { sessionRef.current = null; onClose() }
    } catch { setError('未收到交还确认，请核对执行节点状态') }
    finally { setBusy(false) }
  }
  async function connect(mode = 'view') {
    if (busy || !walker?.takeover_ready || !walker.worker_id || (walker.readonly_only && walker.access !== 'readonly')) return
    const current = ++generation.current
    setBusy(true); setError(''); setStatus('正在打开')
    try {
      setPaused(mode === 'pause')
      const opened = await transport.openTerminal(item.id, { mode, job_id: walker.job_id, worker_id: walker.worker_id })
      if (generation.current !== current) {
        await transport.closeTerminal(opened.terminal_id)
        return
      }
      sessionRef.current = opened
      setSession(opened)
    } catch (cause) {
      if (current !== generation.current) return
      setStatus('未连接')
      setError(cause instanceof Error ? cause.message : '无法打开交互会话')
    } finally { if (generation.current === current) setBusy(false) }
  }
  const path = walker?.workspace_path
  return <section className="worker-shell" data-takeover-panel aria-label="工作机接管">
    <header>
      <span className="terminal-dot" data-live={status === '已连接'} />
      <strong>{walker?.worker_name || walker?.worker_id || '执行节点'}</strong>
      <small role="status">{status}</small>
      {path && <button title={path} aria-label="复制工作区路径" onClick={() => void navigator.clipboard.writeText(path).catch(() => setError('无法复制路径'))}>
        <span>{path}</span><Copy size={13} /></button>}
      {paused && session && <><input aria-label="交还说明" placeholder="说明（选填）" maxLength={200} value={note} onChange={e => edit(e.target.value)} />
        <button disabled={busy || status !== '已连接'} onClick={() => void handBack()}>交还继续</button></>}
      <button onClick={onClose}><Unplug size={13} />{session ? '断开' : '返回'}</button>
    </header>
    {error && <p role="alert">{error}</p>}
    {session && walker ? <XtermHost session={session} transport={transport} taskId={item.id}
      target={walker} sessionRef={sessionRef} onStatus={setStatus} /> :
      <div className="terminal-start">
        <SquareTerminal size={23} />
        <h3>{walker?.takeover_ready ? '旁路会话' : '该任务暂无可接管的工作机'}</h3>
        {walker?.reason && <p>{walker.reason}</p>}
        <p>打开与该任务相同工作区的交互会话，原任务保持当前状态。</p>
        {walkers.length > 1 && <select aria-label="选择执行节点" value={walker?.job_id} disabled={busy}
          onChange={event => choose(walkers.find(w => w.job_id === event.target.value))}>
          {walkers.map(w => <option key={w.job_id} value={w.job_id}>{w.executor} · {w.worker_name || w.worker_id} · {w.state} · 第 {w.iteration} 轮</option>)}
        </select>}
        <small>{walker?.executor} · 第 {walker?.iteration} 轮 · {walker?.readonly_only || walker?.access === 'readonly' ? '只读' : '按任务权限'}</small>
        {walker?.takeover_ready && ['leased', 'blocked'].includes(walker.state) &&
          <button disabled={busy} onClick={() => void connect('pause')}>暂停接管</button>}
        {walker?.takeover_ready && !walker.readonly_only && walker.access === 'worktree' && walker.state === 'done' &&
          <button disabled={busy} onClick={() => void connect('resume')}>恢复 CLI 会话</button>}
        <button disabled={busy || !walker?.takeover_ready} onClick={() => void connect()}>{busy ? '正在连接…' : '连接终端'}</button>
      </div>}
  </section>
}
