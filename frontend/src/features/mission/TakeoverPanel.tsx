/** Main-area takeover panel: honest path-B copy, walker chooser and the embedded terminal. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Terminal as TerminalIcon, X } from 'lucide-react'
import type { TerminalSessionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { XtermHost } from './XtermHost'

const HONEST_COPY = '打开与该任务相同工作区的交互会话'

function walkerLine(w: WalkerDto): string {
  const bits = [w.executor || 'worker', w.worker_name || w.worker_id || '未分配']
  if (w.state) bits.push(w.state)
  if (w.iteration) bits.push(`第 ${w.iteration} 轮`)
  return bits.join(' · ')
}

export interface TakeoverPanelProps {
  readonly item: WorkItemDto
  readonly walkers: readonly WalkerDto[]
  readonly transport: KernelTransport
  readonly onClose: () => void
}

export function TakeoverPanel({ item, walkers, transport, onClose }: TakeoverPanelProps) {
  const [session, setSession] = useState<TerminalSessionDto | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [walker, setWalker] = useState<WalkerDto | null>(null)
  const sessionRef = useRef<TerminalSessionDto | null>(null)
  const targetRef = useRef<{ job_id: string; worker_id: string | null } | null>(null)
  const activeRef = useRef(true)
  // Single ready walker: one click straight into the panel (no chooser step).
  const single = walkers.length === 1 && walkers[0].takeover_ready && walkers[0].worker_id ? walkers[0] : null

  const leave = useCallback(async () => {
    const current = sessionRef.current
    activeRef.current = false
    sessionRef.current = null
    targetRef.current = null
    setSession(null)
    if (current) { try { await transport.closeTerminal(current.terminal_id) } catch { /* already gone */ } }
    onClose()
  }, [transport, onClose])

  useEffect(() => () => {
    activeRef.current = false
    const current = sessionRef.current
    if (current) void transport.closeTerminal(current.terminal_id).catch(() => undefined)
  }, [transport])

  const enter = useCallback(async (target: WalkerDto) => {
    if (!target.takeover_ready || !target.worker_id) {
      setError(target.reason || '该 worker 暂不可接管')
      return
    }
    setWalker(target)
    targetRef.current = { job_id: target.job_id, worker_id: target.worker_id }
    setBusy(true)
    setError('')
    try {
      const opened = await transport.openTerminal(item.id, { job_id: target.job_id, worker_id: target.worker_id })
      sessionRef.current = opened
      setSession(opened)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '无法打开交互会话')
    } finally {
      setBusy(false)
    }
  }, [item.id, transport])

  // Single ready walker: one click straight into the panel (no chooser step).
  useEffect(() => {
    if (single && !sessionRef.current && !busy && !error) void enter(single)
  }, [single, busy, error, enter])

  return (
    <section className="takeover" data-takeover-panel aria-label="工作机接管">
      <header className="takeover__bar">
        <TerminalIcon size={12} aria-hidden="true" />
        <span className="takeover__goal" title={item.goal}>{item.goal}</span>
        {walker ? <span className="takeover__meta">{walkerLine(walker)}</span> : null}
        <span className="takeover__honest">{HONEST_COPY}</span>
        <button type="button" className="takeover__leave" onClick={() => void leave()}>离开</button>
        <button type="button" className="takeover__close" aria-label="关闭接管面板" onClick={() => void leave()}><X size={12} aria-hidden="true" /></button>
      </header>
      {error ? <p className="takeover__error" role="alert">{error}</p> : null}
      {session ? (
        <XtermHost session={session} transport={transport} taskId={item.id}
          target={targetRef.current ?? undefined} sessionRef={sessionRef} activeRef={activeRef} />
      ) : walkers.length > 1 ? (
        <div className="takeover__chooser" data-takeover-chooser>
          <p className="takeover__chooser-title">选择工作机</p>
          <div className="takeover__chooser-list">
            {walkers.map((w) => (
              <button key={w.job_id} type="button" className="takeover__choice" disabled={!w.takeover_ready || busy}
                onClick={() => void enter(w)} title={w.reason || walkerLine(w)}>
                <span className="takeover__choice-line">{walkerLine(w)}</span>
                {w.reason ? <span className="takeover__choice-reason">{w.reason}</span> : null}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="takeover__empty">
          <p>{busy ? '正在打开交互会话…' : '该任务暂无可接管的工作机'}</p>
          {/* Single walker that is not ready: show the ledger's reason, not a generic empty state. */}
          {!busy && walkers.length === 1 && walkers[0].reason ? <p className="takeover__choice-reason">{walkers[0].reason}</p> : null}
          <p className="takeover__note">这是旁路会话，不会中断原任务；隔离配置目录未登录时会如实报错。</p>
        </div>
      )}
    </section>
  )
}
