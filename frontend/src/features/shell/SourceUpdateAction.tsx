import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { CircleArrowUp } from 'lucide-react'
import { TransportError, KernelTransport } from '../../lib/transport'

const sameOrigin = new KernelTransport()
const sha = /^[0-9a-f]{40}$/
const version = /^(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}$/
const phases = { preparing: '准备中', draining: '等待中', switching: '切换中' } as const
type Status = {
  state: string; version?: string; installed_commit: string
  phase: 'idle' | 'failed' | keyof typeof phases
}
type Ticket = {
  id: string; expires: number
  preview: { current_tag: string; target_tag: string; target_commit: string; notes: string; risk: 'non_breaking' | 'breaking_reversible' }
}

function record(x: unknown): x is Record<string, unknown> {
  return !!x && typeof x === 'object' && !Array.isArray(x)
}

function isStatus(x: unknown): x is Status {
  return record(x) && x.update_enabled === true && typeof x.installed_commit === 'string' && sha.test(x.installed_commit)
    && typeof x.state === 'string' && ['available', 'current', 'checking', 'unavailable'].includes(x.state)
    && typeof x.phase === 'string' && ['idle', 'failed', ...Object.keys(phases)].includes(x.phase)
    && (x.state !== 'available' || (typeof x.version === 'string' && version.test(x.version)))
}

function review(x: unknown, status: Status): Ticket {
  if (record(x) && x.state === 'awaiting_confirmation' && x.update_started === false
    && typeof x.id === 'string' && /^[A-Za-z0-9_-]{43}$/.test(x.id)
    && typeof x.expires_in === 'number' && x.expires_in > 0 && x.expires_in <= 60) {
    const p = x.preview
    if (record(p) && typeof p.instance_id === 'string' && /^[\w-]{1,128}$/.test(p.instance_id)
      && p.current_commit === status.installed_commit && typeof p.current_tag === 'string'
      && p.current_tag.startsWith('v') && version.test(p.current_tag.slice(1))
      && p.target_tag === 'v' + status.version && typeof p.target_commit === 'string'
      && sha.test(p.target_commit) && p.target_commit !== status.installed_commit
      && typeof p.notes === 'string' && p.notes.trim() && p.notes.length <= 4096
      && (p.risk === 'non_breaking' || p.risk === 'breaking_reversible')) {
      return { id: x.id, expires: Date.now() + 1000 * x.expires_in, preview: p as Ticket['preview'] }
    }
  }
  throw new Error('无效的更新预览')
}

function reloadPage() { window.location.reload() }

/** Poll only the local monitor. Never infer a running version from a successful POST. */
export function SourceUpdateAction({ transport = sameOrigin, reload = reloadPage }: {
  transport?: Pick<KernelTransport, 'sourceUpdate'>; reload?: () => void
}) {
  // Mount inside the existing footer without replacing or restyling any of its controls.
  const [footer, setFooter] = useState<HTMLElement | null>(null)
  useEffect(() => { setFooter(document.querySelector('.mc-rail__footer')) }, [])
  const [status, setStatus] = useState<Status | null>(null)
  const [ticket, setTicket] = useState<Ticket | null>(null)
  const [busy, setBusy] = useState(false)
  const [tracking, setTracking] = useState<{ commit: string; until: number } | null>(null)
  const [error, setError] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      const next = await transport.sourceUpdate('status').catch(() => null)
      if (stopped) return
      const value = isStatus(next) ? next : null
      setStatus(value)
      if (tracking) {
        if (value?.phase === 'idle' && value.installed_commit === tracking.commit) {
          reload()
          return
        }
        if (value?.phase === 'failed' || Date.now() >= tracking.until) {
          setError(value?.phase === 'failed' ? '更新失败，请重新查看版本后再试。' : '尚未确认版本切换，请刷新页面查看当前版本。')
          setTracking(null)
          return
        }
      }
      timer = setTimeout(poll, tracking ? 1500 : 30_000)
    }
    void poll()
    return () => { stopped = true; clearTimeout(timer) }
  }, [transport, tracking, reload])

  useEffect(() => {
    if (ticket || error) dialog.current?.showModal?.()
    if (!ticket) return
    const timer = setTimeout(() => {
      setTicket(null)
      setError('确认已过期，请重新查看更新内容。')
    }, ticket.expires - Date.now())
    return () => clearTimeout(timer)
  }, [ticket, error])

  const stage = status && status.phase !== 'idle' && status.phase !== 'failed' ? phases[status.phase] : ''
  const breaking = ticket?.preview.risk === 'breaking_reversible'

  async function prepare() {
    if (busy || tracking || stage || status?.state !== 'available' || ticket) return
    setBusy(true)
    try {
      setTicket(review(await transport.sourceUpdate('prepare'), status))
    } catch {
      setError('无法获取有效的更新内容，请刷新后再试。')
    } finally { setBusy(false) }
  }

  async function confirm() {
    if (busy || !ticket || Date.now() >= ticket.expires) return
    setBusy(true)
    setTicket(null)
    try {
      const res = await transport.sourceUpdate('confirm', {
        id: ticket.id, ...(breaking ? { acknowledge_breaking: true } : {}),
      })
      if (!record(res) || res.state !== 'accepted' || res.update_started !== true) {
        setError('服务未确认启动更新，请重新查看版本。')
        return
      }
    } catch (e) {
      if (e instanceof TransportError && e.status < 500) {
        setError('更新请求未获确认，请重新查看版本。')
        return
      }
      // The service may have switched while replying. Query status, never replay a confirmation.
    } finally { setBusy(false) }
    setTracking({ commit: ticket.preview.target_commit, until: Date.now() + 5 * 60_000 })
  }

  function close() { setTicket(null); setError('') }

  if (!footer) return null
  return createPortal(<>
    {(status?.state === 'available' || stage || busy || tracking) && (
      <button type="button" data-source-update className="mc-rail__space"
        disabled={!!(stage || busy || tracking || ticket || error)} onClick={prepare} aria-live="polite">
        <CircleArrowUp size={20} aria-hidden="true" />
        <span className="mc-rail__space-label">{stage || (tracking ? '核对中' : busy ? '请求中' : status?.phase === 'failed' ? '重试' : '更新')}</span>
      </button>
    )}
    {(ticket || error) && (
      <dialog ref={dialog} className="mission-modal-dialog" aria-labelledby="source-update-title" onCancel={close}>
        <header className="mission-modal-bar">
          <div className="mission-modal-bar__title-wrap">
            <h2 id="source-update-title">{ticket ? '更新到 ' + ticket.preview.target_tag : '更新提示'}</h2>
          </div>
        </header>
        <div className="mission-modal-body">
          <div className="mission-modal-body__page">
            {ticket ? <>
              <small>当前版本 {ticket.preview.current_tag}</small>
              {breaking && <p role="alert" className="mission-action-badge is-attention">包含破坏性修改，请先阅读更新说明。</p>}
              <div className="focus-turn__prose">{ticket.preview.notes}</div>
            </> : <p role="alert">{error}</p>}
          </div>
        </div>
        <footer className="mission-modal-foot">
          <button type="button" className="pivot-btn" data-source-update-cancel onClick={close}>{ticket ? '稍后' : '关闭'}</button>
          {ticket && <button type="button" data-source-update-confirm className={'pivot-btn ' + (breaking ? 'is-warning' : 'is-primary')}
            onClick={confirm} disabled={busy}>{breaking ? '我了解风险，确认更新' : '确认更新'}</button>}
        </footer>
      </dialog>
    )}
  </>, footer)
}
