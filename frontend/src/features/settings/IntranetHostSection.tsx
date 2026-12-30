import { useEffect, useState } from 'react'
import { Laptop, Plus, Trash2 } from 'lucide-react'
import type { JoinCodeCreatedDto, WorkerNodeDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { CopyButton } from '../mission/CopyButton'
import { CATALOG_LABELS, EXECUTOR_CATALOG } from './executorCatalog'
import { nodeIssue } from './workerReadiness'

interface JoinCodeRow {
  readonly code_id: string
  readonly created_at: string
  readonly expires_at: string
  readonly remaining: number
  readonly note: string
  readonly classes: string[]
}

export interface IntranetHostSectionProps {
  readonly workers: readonly WorkerNodeDto[]
  readonly transport: KernelTransport
  readonly onToggleWorker: (id: string, paused: boolean) => Promise<void>
}

function formatTime(raw?: string | null): string {
  if (!raw) return '暂无上报'
  const date = new Date(raw)
  if (!Number.isFinite(date.getTime())) return raw
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium', hour12: false }).format(date)
}

function reportedAgents(worker: WorkerNodeDto): string[] {
  const labels = worker.labels ?? {}
  return Object.entries(labels)
    .filter(([k, v]) => k.startsWith('executor:') && typeof v === 'string' && v && v !== 'unavailable')
    .map(([k]) => CATALOG_LABELS[k.slice('executor:'.length)] ?? k.slice('executor:'.length))
}

export function IntranetHostSection({ workers, transport, onToggleWorker }: IntranetHostSectionProps) {
  const [busyId, setBusyId] = useState<string | null>(null)
  const [hostError, setHostError] = useState('')
  const [selected, setSelected] = useState<string[]>(['claude-code', 'codex', 'gemini'])
  const [creating, setCreating] = useState(false)
  const [created, setCreated] = useState<JoinCodeCreatedDto | null>(null)
  const [codes, setCodes] = useState<readonly JoinCodeRow[]>([])
  const [codesOpen, setCodesOpen] = useState(false)
  const now = Date.now()

  const onlineCount = workers.filter((w) => !w.revoked && !w.paused && !nodeIssue(w, now)).length

  useEffect(() => {
    if (!codesOpen) return
    let active = true
    void transport.listJoinCodes().then((rows) => {
      if (active) setCodes(rows.filter((r) => r.remaining > 0))
    }).catch(() => undefined)
    return () => { active = false }
  }, [codesOpen, transport, created])

  async function toggle(worker: WorkerNodeDto) {
    if (busyId) return
    setBusyId(worker.id)
    setHostError('')
    try {
      await onToggleWorker(worker.id, !worker.paused)
    } catch (err) {
      setHostError(err instanceof Error ? err.message : '操作失败，请稍后重试。')
    } finally {
      setBusyId(null)
    }
  }

  function flipClass(id: string) {
    setSelected((prev) => prev.includes(id)
      ? (prev.length > 1 ? prev.filter((item) => item !== id) : prev)
      : [...prev, id])
  }

  async function generateCode() {
    if (creating || !selected.length) return
    setCreating(true)
    setHostError('')
    try {
      const next = await transport.createJoinCode(selected, 'remote-host')
      setCreated(next)
    } catch (err) {
      setHostError(err instanceof Error ? err.message : '生成接入命令失败。')
    } finally {
      setCreating(false)
    }
  }

  async function revoke(codeId: string) {
    setHostError('')
    try {
      await transport.revokeJoinCode(codeId)
      setCodes((prev) => prev.filter((row) => row.code_id !== codeId))
      if (created?.code_id === codeId) setCreated(null)
    } catch (err) {
      setHostError(err instanceof Error ? err.message : '撤销接入码失败。')
    }
  }

  return (
    <section className="iah__card" aria-label="执行环境">
      <div className="iah__head">
        <div className="iah__title-wrap">
          <div className="iah__title-row">
            <h2>执行环境</h2>
            <span className={`iah__pill${onlineCount > 0 ? ' iah__pill--ok' : ''}`} data-online-count={onlineCount}>
              <i className="iah__dot" aria-hidden="true" />
              {`${onlineCount} / ${workers.length} 台在线`}
            </span>
          </div>
          <p>默认由当前机器直接执行；需要时可把你的 MacBook 或其他服务器挂进来。</p>
        </div>
      </div>

      {hostError && <p className="iah__notice iah__notice--error" role="alert">{hostError}</p>}

      <div className="iah-hosts">
        {workers.length === 0 ? (
          <p className="iah__notice">暂未检测到在线执行环境，可通过下方按钮接入本机或远程机器。</p>
        ) : workers.map((worker) => {
          const online = !worker.revoked && !worker.paused && !nodeIssue(worker, now)
          const agents = reportedAgents(worker)
          const stateText = worker.revoked ? '已撤销' : worker.paused ? '已暂停' : online ? '在线' : '离线 / 待上报'
          const osText = typeof worker.labels?.os === 'string' ? worker.labels.os : ''
          return (
            <div className="iah-host" key={worker.id} data-iah-host={worker.id}>
              <div className="iah-host__main">
                <div className="iah-host__title">
                  <Laptop size={15} aria-hidden="true" />
                  <span>{worker.name || worker.id}</span>
                  <span className={`iah__pill${online ? ' iah__pill--ok' : worker.paused ? ' iah__pill--warn' : ''}`}>
                    {stateText}
                  </span>
                </div>
                <div className="iah-host__meta">
                  {osText && <span>{osText}</span>}
                  <span>并发 {worker.capacity}</span>
                  <span>最近上报 {formatTime(worker.last_seen_at)}</span>
                  {agents.map((label) => <span className="iah__pill" key={label}>{label}</span>)}
                </div>
              </div>
              {!worker.revoked && (
                <button
                  type="button"
                  className="iah__btn"
                  disabled={busyId === worker.id}
                  onClick={() => void toggle(worker)}
                >
                  {busyId === worker.id ? '处理中…' : worker.paused ? '恢复' : '暂停'}
                </button>
              )}
            </div>
          )
        })}
      </div>

      <details className="iah-remote" onToggle={(e) => setCodesOpen(e.currentTarget.open)}>
        <summary>添加远程机器（MacBook / 其他服务器）</summary>
        <div className="iah-remote__body">
          <div className="iah-remote__chips" role="group" aria-label="要启用的 Agent">
            {EXECUTOR_CATALOG.map((entry) => (
              <button
                key={entry.id}
                type="button"
                className="iah-chip"
                aria-pressed={selected.includes(entry.id)}
                onClick={() => flipClass(entry.id)}
              >
                {entry.label}
              </button>
            ))}
          </div>
          <div className="iah__actions">
            <button
              type="button"
              className="iah__btn iah__btn--primary"
              disabled={creating}
              onClick={() => void generateCode()}
            >
              <Plus size={14} aria-hidden="true" />
              {creating ? '生成中…' : '生成接入命令'}
            </button>
          </div>
          {created && (
            <div className="iah-install">
              <div className="iah-install__head">
                <span>在目标机器终端运行下方命令（有效期至 {formatTime(created.expires_at)}）</span>
              </div>
              <div className="iah-cmd">
                <code>{created.command}</code>
                <CopyButton text={created.command} label="复制接入命令" />
              </div>
            </div>
          )}
          {codes.length > 0 && (
            <ul className="iah-codes" aria-label="有效接入码">
              {codes.map((row) => (
                <li key={row.code_id}>
                  <span>{row.classes.map((c) => CATALOG_LABELS[c] ?? c).join(' · ')} · 剩余 {row.remaining} 次 · 过期 {formatTime(row.expires_at)}</span>
                  <button type="button" className="iah__btn iah__btn--danger" onClick={() => void revoke(row.code_id)}>
                    <Trash2 size={13} aria-hidden="true" /> 撤销
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </details>
    </section>
  )
}
