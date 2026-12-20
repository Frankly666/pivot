import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, ChevronRight, ExternalLink, RefreshCw } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { isIntranetHttp } from '../../lib/cloud'
import { requestUuid } from '../../lib/ids'
import ExecutorAgentIcon from './ExecutorAgentIcon'
import { EXECUTOR_CATALOG, GUIDES, WORKER_CLASSES } from './executorCatalog'
import './cloud-setup.css'

type CloudStatus = {
  catalog_state: 'empty' | 'verified' | 'unverified' | 'timeout' | 'unavailable'
  models: string[]
  selected: string | null
  verified_at: string | null
  worker: 'unavailable'
}

type ExecutorState = 'unconfigured' | 'partial' | 'online'
type ExecutorReason = 'no_registration' | 'pending_report' | 'stale' | 'paused' | 'missing_adapter' | 'revoked'
type ExecutorNodeCounts = {
  readonly total: number
  readonly online: number
  readonly pending_report: number
  readonly stale: number
  readonly paused: number
  readonly revoked: number
  readonly unclassified: number
}
type ExecutorStatusEntry = {
  readonly id: string
  readonly state: ExecutorState
  readonly reason: ExecutorReason | null
  readonly online_nodes: number
  readonly last_report_at: string | null
}
type ExecutorStatus = {
  readonly checked_at: string
  readonly valid_until: string
  readonly state: ExecutorState
  readonly last_report_at: string | null
  readonly nodes: ExecutorNodeCounts
  readonly executors: readonly ExecutorStatusEntry[]
}

const request = { mode: 'same-origin', credentials: 'same-origin', cache: 'no-store', redirect: 'error' } as const
const path = '/pivot2/api/v1/user/cloud/'
const executorStatusPath = path + 'executor-status'
const EXECUTOR_STATES: readonly ExecutorState[] = ['unconfigured', 'partial', 'online']
const EXECUTOR_REASONS: readonly ExecutorReason[] = [
  'no_registration', 'pending_report', 'stale', 'paused', 'missing_adapter', 'revoked',
]
const NODE_COUNT_KEYS = [
  'total', 'online', 'pending_report', 'stale', 'paused', 'revoked', 'unclassified',
] as const
const WORKER_PRESETS = EXECUTOR_CATALOG.filter(entry => WORKER_CLASSES.includes(entry.id))
const FUTURE_PRESETS = EXECUTOR_CATALOG.filter(entry => entry.group === 'magpie-soon')
const EXECUTOR_STATE_LABEL: Record<ExecutorState, string> = {
  unconfigured: '未配置',
  partial: '部分配置',
  online: '已在线',
}
const EXECUTOR_STATE_DETAIL: Record<ExecutorState, string> = {
  unconfigured: '尚未看到节点登记记录。请按下方官方预设与服务器终端准备步骤检查。',
  partial: '已有节点登记，但尚未满足在线条件：可能待上报、上报已过期、已暂停、已撤销，或缺少对应适配器。',
  online: '最近 90 秒内有未撤销、未暂停的节点上报调度能力，并报告了对应适配器；不代表授权、推理或接单成功。',
}
const REASON_DETAIL: Record<ExecutorReason, string> = {
  no_registration: '尚未看到节点登记记录，这不代表服务器没有安装该 CLI。',
  pending_report: '节点已登记，尚未收到有效的调度上报。',
  stale: '最近一次有效上报已超过 90 秒，当前不计为在线。',
  paused: '对应节点已暂停，恢复并重新上报后才可能在线。',
  missing_adapter: '节点有最近的调度上报，但没有报告该工具类适配器。',
  revoked: '对应节点已撤销，不再计为在线。',
}
const probeFallback = '未收到指定模型的完整兼容回复，请检查 Magpie 配置。'
const probeMessages = new Map<string, string>([
  ['timeout', '所选模型在 30 秒内未完成验证。请稍后重试，或检查 Magpie 线路的响应速度。'],
  ['gateway_unavailable', 'Magpie 网关暂时不可用，未能完成验证。请检查 Magpie 连接后重试。'],
  ['upstream_rejected', '上游供应商拒绝了验证请求。请检查供应商凭据和额度，以及该模型是否可用。'],
  ['not_event_stream', '所选模型未返回标准流式文本响应。请检查 Magpie 线路的兼容性后重试。'],
  ['too_large', '所选模型的验证响应超出限制。请检查 Magpie 线路配置后重试。'],
  ['invalid_stream', '所选模型返回的流式响应格式无效。请检查模型兼容性后重试。'],
  ['model_mismatch', '上游返回的模型与所选线路不一致。请检查 Magpie 线路映射。'],
  ['unsupported_content', '所选模型返回了非普通文本内容，无法完成验证。请检查模型兼容性后重试。'],
  ['incomplete_answer', '所选模型未返回完整文本答案。请检查模型兼容性后重试。'],
  ['answer_mismatch', '所选模型未按要求原样返回测试 JSON。请检查模型兼容性后重试。'],
])

export function probeFailureMessage(detail: unknown): string {
  return typeof detail === 'string' ? probeMessages.get(detail) ?? probeFallback : probeFallback
}

export async function readProbeFailure(response: Response): Promise<string> {
  try {
    const payload: unknown = await response.json()
    if (payload !== null && typeof payload === 'object' && 'detail' in payload) {
      return probeFailureMessage((payload as { detail?: unknown }).detail)
    }
  } catch {
    return probeFallback
  }
  return probeFallback
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isDateString(value: unknown): value is string {
  return typeof value === 'string' && Number.isFinite(Date.parse(value))
}

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

export function parseExecutorStatus(value: unknown): ExecutorStatus | undefined {
  if (!isRecord(value) || !isDateString(value.checked_at) || !isDateString(value.valid_until)) return undefined
  if (typeof value.state !== 'string' || !EXECUTOR_STATES.includes(value.state as ExecutorState)) return undefined
  const overallState = value.state as ExecutorState
  let lastReportAt: string | null
  if (value.last_report_at === null) lastReportAt = null
  else if (isDateString(value.last_report_at)) lastReportAt = value.last_report_at
  else return undefined
  if (!isRecord(value.nodes) || !Array.isArray(value.executors)) return undefined
  if (value.executors.length !== WORKER_CLASSES.length) return undefined

  const nodes = {} as Record<(typeof NODE_COUNT_KEYS)[number], number>
  for (const key of NODE_COUNT_KEYS) {
    const count = value.nodes[key]
    if (!isCount(count)) return undefined
    nodes[key] = count
  }
  if (nodes.total !== nodes.online + nodes.pending_report + nodes.stale
      + nodes.paused + nodes.revoked + nodes.unclassified) return undefined

  const seen = new Set<string>()
  const executors: ExecutorStatusEntry[] = []
  for (const raw of value.executors) {
    if (!isRecord(raw) || typeof raw.id !== 'string' || !WORKER_CLASSES.includes(raw.id) || seen.has(raw.id)) {
      return undefined
    }
    const id = raw.id
    seen.add(id)
    if (typeof raw.state !== 'string' || !EXECUTOR_STATES.includes(raw.state as ExecutorState)) return undefined
    const state = raw.state as ExecutorState
    if (!isCount(raw.online_nodes)) return undefined
    if (raw.online_nodes > nodes.online) return undefined
    let entryLastReport: string | null
    if (raw.last_report_at === null) entryLastReport = null
    else if (isDateString(raw.last_report_at)) entryLastReport = raw.last_report_at
    else return undefined

    let reason: ExecutorReason | null
    if (state === 'online') {
      if (raw.reason !== null || raw.online_nodes < 1) return undefined
      reason = null
    } else if (state === 'unconfigured') {
      if (raw.reason !== 'no_registration' || raw.online_nodes !== 0) return undefined
      reason = 'no_registration'
    } else if (state === 'partial') {
      if (typeof raw.reason !== 'string' || raw.reason === 'no_registration'
          || !EXECUTOR_REASONS.includes(raw.reason as ExecutorReason) || raw.online_nodes !== 0) {
        return undefined
      }
      reason = raw.reason as ExecutorReason
    } else {
      return undefined
    }
    executors.push({
      id,
      state,
      reason,
      online_nodes: raw.online_nodes,
      last_report_at: entryLastReport,
    })
  }
  if (seen.size !== WORKER_CLASSES.length) return undefined

  const derivedState: ExecutorState = nodes.total === 0 ? 'unconfigured'
    : executors.some(item => item.state === 'online') ? 'online' : 'partial'
  if (overallState !== derivedState) return undefined
  if ((nodes.online > 0) !== executors.some(item => item.state === 'online')) return undefined
  return {
    checked_at: value.checked_at,
    valid_until: value.valid_until,
    state: overallState,
    last_report_at: lastReportAt,
    nodes,
    executors,
  }
}

function formatTime(value: string) {
  const date = new Date(value)
  return Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium', hour12: false }).format(date)
    : value
}

export async function readStatus(signal?: AbortSignal): Promise<CloudStatus> {
  const result = await fetch(path + 'status', { ...request, signal })
  if (!result.ok) throw new Error()
  return result.json()
}

export async function readExecutorStatus(signal?: AbortSignal): Promise<unknown> {
  const result = await fetch(executorStatusPath, { ...request, signal })
  if (!result.ok) throw new Error()
  return result.json()
}

export function directoryLabel(value: CloudStatus) {
  switch (value.catalog_state) {
    case 'unverified': return '尚未读取模型目录'
    case 'empty': return '目录为空，请先配置 Magpie'
    case 'timeout': return '读取目录超时，请稍后刷新'
    case 'unavailable': return '目录不可用，请检查 Magpie 连接'
    case 'verified': return value.models.length ? '已读取目录' : '目录里没有明确的供应商/模型 ID'
  }
}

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
  const selected = status?.selected
  const verified = !!status?.verified_at && !!selected
  const busy = pending !== null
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
      const result = await fetch(path + 'verify', {
        ...request, method: 'POST', headers: { 'Content-Type': 'application/json',
          'X-Pivot-Intent': 'cloud', 'X-Command-Id': requestUuid() },
        body: JSON.stringify({ model: candidate, confirm: 'test-and-select' }),
      })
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
            <button type="button" className="p2-cloud__btn" disabled={busy} aria-busy={pending === 'read'} onClick={() => void refresh()}>
              <RefreshCw size={16} aria-hidden="true" className={pending === 'read' ? 'animate-spin' : undefined}/>{pending === 'read' ? '读取中' : '刷新目录'}
            </button>
          </div>
          {selected && <div className="cloud-setup__saved">
            {verified && <CheckCircle2 aria-hidden="true" size={16}/>}
            <span>{verified ? '已验证文本对话' : '已保存，需重新验证'} · <bdi>{selected}</bdi></span>
          </div>}
          {!!status?.models.length && <div className="p2-cloud__form">
            <label htmlFor="cloud-model-select">选择供应商和模型</label>
            <select id="cloud-model-select" value={candidate} disabled={busy} onChange={e => { choose(e.currentTarget.value); warn('') }}>
              <option value="">请选择模型</option>
              {status.models.map(id => <option value={id} key={id}>{id}</option>)}
            </select>
            {candidate && <p className="p2-cloud__hint">将验证 <bdi>{candidate}</bdi>。只发送一次测试文本，可能消耗额度。成功后用于后续对话及对话摘要。</p>}
            <button type="button" className="cloud-setup__confirm p2-cloud__btn p2-cloud__btn--primary" disabled={!candidate || busy}
              aria-busy={pending === 'verify'} onClick={() => void verify()}>{pending === 'verify' ? '正在验证…' : '验证并使用'}</button>
          </div>}
          {notice && <p className="p2-cloud__alert" role="alert">{notice}</p>}
        </div>
      </div>
      <div className="cloud-setup__group cloud-setup__agent-guide p2-cloud__card p2-cloud__steps" data-executor-guide="" aria-label="执行节点与 Agent">
        <section className="cloud-setup__step" data-cloud-step="status" aria-labelledby="cloud-executor-status">
          <div className="cloud-setup__step-head">
            <span className="cloud-setup__step-index" aria-hidden="true">1</span>
            <div className="cloud-setup__step-title">
              <h3 id="cloud-executor-status">节点状态</h3>
              <p>{executorSummary}</p>
              <p className="cloud-setup__hint">未配置仅表示尚未看到节点登记记录，不代表服务器未安装 CLI。</p>
            </div>
            <span className={`cloud-setup__state${confirmedExecutors?.state === 'online' ? ' is-online' : ''}`}
              data-executor-state={executorStateKey} role="status" aria-live="polite">
              <i className="p2-cloud__state-dot" aria-hidden="true" />
              {executorStateLabel}
            </span>
          </div>
          {confirmedExecutors && <>
            <dl className="cloud-setup__counts" aria-label="节点统计">
              <div><dt>已登记</dt><dd>{confirmedExecutors.nodes.total}</dd></div>
              <div><dt>已在线</dt><dd>{confirmedExecutors.nodes.online}</dd></div>
              <div><dt>待上报</dt><dd>{confirmedExecutors.nodes.pending_report}</dd></div>
              <div><dt>陈旧</dt><dd>{confirmedExecutors.nodes.stale}</dd></div>
              <div><dt>已暂停</dt><dd>{confirmedExecutors.nodes.paused}</dd></div>
              <div><dt>已撤销</dt><dd>{confirmedExecutors.nodes.revoked}</dd></div>
              <div><dt>无法归类</dt><dd>{confirmedExecutors.nodes.unclassified}</dd></div>
            </dl>
            {confirmedExecutors.nodes.unclassified > 0 &&
              <p className="cloud-setup__hint">未报告固定工具类的节点不会点亮任何 Agent。</p>}
            {confirmedExecutors.last_report_at &&
              <p className="cloud-setup__meta">最近有效上报：<time dateTime={confirmedExecutors.last_report_at}>{formatTime(confirmedExecutors.last_report_at)}</time></p>}
          </>}
        </section>
        <section className="cloud-setup__step" data-cloud-step="presets" aria-labelledby="cloud-executor-presets">
          <div className="cloud-setup__step-head">
            <span className="cloud-setup__step-index" aria-hidden="true">2</span>
            <div className="cloud-setup__step-title">
              <h3 id="cloud-executor-presets">官方预设</h3>
              <p>Claude Code 是当前唯一内置适配器；其他预设需要节点实际报告对应适配器，未来类标尚未接入。</p>
            </div>
          </div>
          <div className="cloud-setup__presets">
            {WORKER_PRESETS.map(entry => {
              const guide = GUIDES[entry.id]
              const item = confirmedExecutors?.executors.find(executor => executor.id === entry.id)
              const presetState = item?.state ?? 'unknown'
              const presetLabel = item ? EXECUTOR_STATE_LABEL[item.state] : '状态未确认'
              const presetNote = entry.id === 'claude-code' ? '唯一内置适配器'
                : item?.state === 'online' ? '非内置预设 · 节点已实报' : '非内置预设 · 待节点实报'
              const presetDetail = !item ? '状态未确认，请重新检查。'
                : item.state === 'online' ? '最近 90 秒内有效上报，并报告了对应适配器。'
                  : REASON_DETAIL[item.reason ?? 'pending_report']
              return <article className="cloud-setup__preset" key={entry.id}
                data-preset={entry.id} data-preset-state={presetState}>
                <div className="cloud-setup__preset-head">
                  <ExecutorAgentIcon executorClass={entry.id} size={28} />
                  <div className="cloud-setup__preset-title">
                    <h4>{entry.label}</h4>
                    {guide && <p>{guide.use}</p>}
                  </div>
                  <span className="cloud-setup__preset-state">{presetLabel}</span>
                </div>
                <p className="cloud-setup__preset-note">{presetNote}</p>
                <p className="cloud-setup__preset-detail">{presetDetail}</p>
                {item?.last_report_at &&
                  <p className="cloud-setup__preset-detail">最近有效上报：<time dateTime={item.last_report_at}>{formatTime(item.last_report_at)}</time></p>}
                {guide && <div className="cloud-setup__preset-links">
                  <a href={guide.url} target="_blank" rel="noopener noreferrer">官方安装指南 <ExternalLink size={16} aria-hidden="true"/></a>
                  <code>{guide.command} --version</code>
                </div>}
              </article>
            })}
          </div>
          {FUTURE_PRESETS.length > 0 && <div className="cloud-setup__future">
            <h4>未来预设</h4>
            <ul>
              {FUTURE_PRESETS.map(entry => <li key={entry.id} data-future-preset={entry.id}>
                <b>{entry.label}</b><span>未来类标 · 尚未接入</span>
              </li>)}
            </ul>
          </div>}
        </section>
        <section className="cloud-setup__step" data-cloud-step="terminal" aria-labelledby="cloud-executor-terminal">
          <div className="cloud-setup__step-head">
            <span className="cloud-setup__step-index" aria-hidden="true">3</span>
            <div className="cloud-setup__step-title">
              <h3 id="cloud-executor-terminal">服务器终端准备</h3>
              <p>请在服务器的受信终端中自行核对 CLI 版本并完成已批准的主机接入流程。此页面不连接服务器 Shell，不生成主机接入说明，也不会自动安装或登记节点。</p>
            </div>
          </div>
          <ul className="cloud-setup__checks" aria-label="固定版本检查">
            {WORKER_PRESETS.map(entry => {
              const guide = GUIDES[entry.id]
              return guide ? <li key={entry.id}>
                <span>{entry.label}（{entry.id === 'claude-code' ? '内置适配器' : '待节点实报'}）</span>
                <code>{guide.command} --version</code>
              </li> : null
            })}
          </ul>
          <p>以上是固定版本检查示例，不会由本页执行。确认 CLI 可用后，请按受批准的主机接入流程登记节点并启动 Worker；完成后重新检查，上方会读取真实节点状态。</p>
        </section>
        <section className="cloud-setup__step cloud-setup__recheck" data-cloud-step="recheck" aria-labelledby="cloud-executor-recheck">
          <div>
            <div className="cloud-setup__step-head">
              <span className="cloud-setup__step-index" aria-hidden="true">4</span>
              <div className="cloud-setup__step-title">
                <h3 id="cloud-executor-recheck">重新检查</h3>
                <p>重新读取现有节点登记与最近上报。只读检查，不写库、不探测、不派发任务，也不调用模型。</p>
              </div>
            </div>
            {confirmedExecutors && <p className="cloud-setup__meta">上次检查：<time dateTime={confirmedExecutors.checked_at}>{formatTime(confirmedExecutors.checked_at)}</time></p>}
          </div>
          <button type="button" className="p2-cloud__btn" data-executor-check="" aria-label="重新检查" aria-busy={executorPending}
            disabled={executorPending} onClick={recheckExecutors}>
            <RefreshCw size={16} aria-hidden="true" className={executorPending ? 'animate-spin' : undefined}/>
            {executorPending ? '检查中…' : '重新检查'}
          </button>
        </section>
      </div>
    </div>
  </section>
}
