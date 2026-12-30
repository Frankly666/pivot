import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, ChevronRight, RefreshCw } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { isIntranetHttp } from '../../lib/cloud'
import { requestCloudSetup } from '../../lib/transport'
import { GroupedModelSelect } from './GroupedModelSelect'
import { CloudExecutorGuide } from './CloudExecutorGuide'
import { pushStatusToast } from '../../ui/CraftToast'
import { useFullTurnSpin } from '../../ui/waitingMotion'
import {
  EXECUTOR_STATE_DETAIL, EXECUTOR_STATE_LABEL, parseExecutorStatus, readProbeFailure,
  readExecutorStatus, readStatus, directoryLabel, type CloudStatus, type ExecutorStatus,
} from './cloudSetupModel'
import './cloud-setup.css'

export {
  parseExecutorStatus, probeFailureMessage, readProbeFailure, readExecutorStatus, readStatus, directoryLabel,
} from './cloudSetupModel'
export type { CloudStatus, ExecutorStatus } from './cloudSetupModel'

export function CloudSetup({ dispatch, page = false }: {
  readonly dispatch: Pick<ScreenProps['dispatch'], 'refreshModels'>
  readonly page?: boolean
}) {
  const [status, setStatus] = useState<CloudStatus>()
  const [candidate, choose] = useState('')
  const [pending, setPending] = useState<'read' | 'verify' | null>('read')
  const [notice, warn] = useState('')
  const [executorStatus, setExecutorStatus] = useState<ExecutorStatus>()
  const [executorPending, setExecutorPending] = useState(true)
  const [executorNotice, setExecutorNotice] = useState('')
  const [executorRevision, setExecutorRevision] = useState(0)
  const [browserOnline, setBrowserOnline] = useState(() => typeof navigator === 'undefined' || navigator.onLine !== false)
  const inFlight = useRef(false)
  const manualRefresh = useRef(false)
  const selected = status?.selected
  const verified = !!status?.verified_at && !!selected
  const busy = pending !== null
  const refreshSpin = useFullTurnSpin(busy, 640)
  const confirmedExecutors = executorStatus && Date.parse(executorStatus.valid_until) > Date.now()
    ? executorStatus : undefined
  const executorStateKey = confirmedExecutors?.state ?? (executorPending ? 'checking' : 'unknown')
  const executorStateLabel = executorStateKey === 'checking' ? '正在检查…'
    : executorStateKey === 'unknown' ? '状态未确认' : EXECUTOR_STATE_LABEL[executorStateKey]
  const executorSummary = executorNotice || (confirmedExecutors
    ? EXECUTOR_STATE_DETAIL[confirmedExecutors.state]
    : executorStateKey === 'checking'
      ? '正在读取节点登记与最近上报。'
      : '节点状态未确认。断线、升级中或字段不兼容时不会保留在线状态。')
  useEffect(() => {
    if (!busy && manualRefresh.current) { manualRefresh.current = false; pushStatusToast('模型目录已刷新', 'ok', 2600) }
  }, [busy])

  useEffect(() => {
    const current = new AbortController()
    void readStatus(current.signal).then(value => {
      if (!current.signal.aborted) setStatus(value)
    }).catch(() => {
      if (!current.signal.aborted) warn('暂时无法读取设置，请刷新或重新登录。')
    }).finally(() => { if (!current.signal.aborted) setPending(null) })
    return () => current.abort()
  }, [])

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return
    const online = () => setBrowserOnline(true)
    const offline = () => setBrowserOnline(false)
    window.addEventListener('online', online)
    window.addEventListener('offline', offline)
    return () => {
      window.removeEventListener('online', online)
      window.removeEventListener('offline', offline)
    }
  }, [])

  useEffect(() => {
    if (!browserOnline) {
      setExecutorStatus(undefined)
      setExecutorNotice('连接中断，节点状态未确认。请恢复连接后重新检查。')
      setExecutorPending(false)
      return
    }
    const current = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    setExecutorStatus(undefined)
    setExecutorNotice('')
    setExecutorPending(true)
    void readExecutorStatus(current.signal).then(value => {
      if (current.signal.aborted) return
      const parsed = parseExecutorStatus(value)
      if (!parsed) {
        setExecutorStatus(undefined)
        setExecutorNotice('节点状态字段不兼容或响应无效，当前状态未确认。请重新检查。')
        return
      }
      const remaining = Date.parse(parsed.valid_until) - Date.now()
      if (remaining <= 0) {
        setExecutorStatus(undefined)
        setExecutorNotice('节点状态已过期，正在重新检查。')
        timer = setTimeout(() => setExecutorRevision(value => value + 1), 1000)
        return
      }
      setExecutorStatus(parsed)
      timer = setTimeout(() => {
        setExecutorStatus(undefined)
        setExecutorRevision(value => value + 1)
      }, Math.min(remaining, 90_000))
    }).catch(() => {
      if (current.signal.aborted) return
      setExecutorStatus(undefined)
      setExecutorNotice('连接中断或服务升级中，节点状态未确认。请稍后重新检查。')
    }).finally(() => {
      if (!current.signal.aborted) setExecutorPending(false)
    })
    return () => {
      current.abort()
      if (timer !== undefined) clearTimeout(timer)
    }
  }, [browserOnline, executorRevision])

  function recheckExecutors() {
    if (executorPending) return
    setExecutorStatus(undefined)
    setExecutorNotice('')
    setExecutorPending(true)
    setExecutorRevision(value => value + 1)
  }

  async function refresh() {
    if (inFlight.current || busy) return
    inFlight.current = true
    choose('')
    warn('')
    setPending('read')
    try {
      await dispatch.refreshModels()
      setStatus(await readStatus())
    } catch {
      setStatus(undefined)
      warn('本次未能读取目录，请检查连接后刷新。')
    } finally { inFlight.current = false; setPending(null) }
  }

  async function verify() {
    if (inFlight.current || busy || !candidate || !status?.models.includes(candidate)) return
    inFlight.current = true
    setPending('verify')
    warn('')
    try {
      const result = await requestCloudSetup('verify', { model: candidate, confirm: 'test-and-select' })
      if (!result.ok) {
        // Never put an upstream response, credentials or a raw transport error into the UI.
        if (result.status === 403) warn('登录已失效，请重新登录。')
        else if (result.status === 429) warn('刚刚已验证过，请稍后再试。')
        else if (result.status === 422) {
          warn(await readProbeFailure(result))
          const current = await readStatus().catch(() => undefined)
          if (current) setStatus(current)
          return
        }
        else warn('未确认验证结果，请先刷新查看，避免重复调用。')
        setStatus(await readStatus())
        return
      }
      setStatus(await result.json())
      await dispatch.refreshModels()
      setStatus(await readStatus())
    } catch {
      setStatus(undefined)
      warn('连接中断。请先刷新查看结果，避免重复调用。')
    } finally { choose(''); inFlight.current = false; setPending(null) }
  }

  return <section className="cloud-setup p2-cloud-setup" data-page={page} aria-label="Magpie 云端连接">
    <div className="cloud-setup__body">
      <header className="p2-cloud__header">
        <div className="p2-cloud__heading">
          {page ? <h1>Magpie</h1> : <h2>主脑模型</h2>}
          <p>Pivot 已安装，未配置模型也能使用工作台。供应商和账号由你在 Magpie 中管理。</p>
        </div>
        {isIntranetHttp() ? <span className="p2-cloud__device-note">设备由内网入口管理</span> :
          <a className="p2-cloud__device-link" href="/devices">管理登录设备<ChevronRight size={16} aria-hidden="true"/></a>}
      </header>
      <div className="cloud-setup__group p2-cloud__card">
        <details open={status?.catalog_state === 'empty'}>
          <summary>如何配置供应商？</summary>
          <p>请服务器管理员在电脑上进入服务器的私有 Magpie 官方管理页，自行登录或添加供应商。完成后回到这里刷新目录。</p>
          <p>此云端页面未接入管理登录。请勿公开管理端口，也不要在对话里发送密钥或验证码。</p>
        </details>
        <div className="cloud-setup__route p2-cloud__route">
          <div className="cloud-setup__line p2-cloud__line">
            <div className="p2-cloud__title-block">
              <h3>模型目录</h3>
              <p role="status">{status ? directoryLabel(status) : pending === 'read' ? '正在读取设置…' : '状态未确认'}</p>
            </div>
            <button type="button" className="p2-cloud__btn" disabled={busy} aria-busy={pending === 'read'} onClick={() => { manualRefresh.current = true; refreshSpin.trigger(); void refresh() }}>
              <RefreshCw size={16} aria-hidden="true" className={refreshSpin.spinning ? 'craft-spin-turn' : undefined}/>{pending === 'read' ? '读取中' : '刷新目录'}
            </button>
          </div>
          {selected && <div className="cloud-setup__saved">
            {verified && <CheckCircle2 aria-hidden="true" size={16}/>}
            <span>{verified ? '已验证文本对话' : '已保存，需重新验证'} · <span dir="auto">{selected}</span></span>
          </div>}
          {!!status?.models.length && <div className="p2-cloud__form">
            <label htmlFor="cloud-model-select">选择供应商和模型</label>
            <GroupedModelSelect
              id="cloud-model-select"
              role="super-agent"
              ariaLabel="选择模型"
              value={candidate}
              models={status.models}
              disabled={busy}
              placeholder="请选择模型"
              onChange={(next) => { choose(next); warn('') }}
            />
            {candidate && <p className="p2-cloud__hint">将验证 <span dir="auto">{candidate}</span>。只发送一次测试文本，可能消耗额度。成功后用于后续对话及对话摘要。</p>}
            <button type="button" className="cloud-setup__confirm p2-cloud__btn p2-cloud__btn--primary" disabled={!candidate || busy}
              aria-busy={pending === 'verify'} onClick={() => void verify()}>{pending === 'verify' ? '正在验证…' : '验证并使用'}</button>
          </div>}
          {notice && <p className="p2-cloud__alert" role="alert">{notice}</p>}
        </div>
      </div>
      <CloudExecutorGuide
        confirmedExecutors={confirmedExecutors}
        executorPending={executorPending}
        executorStateKey={executorStateKey}
        executorStateLabel={executorStateLabel}
        executorSummary={executorSummary}
        onRecheck={recheckExecutors}
      />
    </div>
  </section>
}
