import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, ChevronRight, RefreshCw } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { isIntranetHttp } from '../../lib/cloud'
import { requestUuid } from '../../lib/ids'
import './cloud-setup.css'

type CloudStatus = {
  catalog_state: 'empty' | 'verified' | 'unverified' | 'timeout' | 'unavailable'
  models: string[]
  selected: string | null
  verified_at: string | null
  worker: 'unavailable'
}

const request = { mode: 'same-origin', credentials: 'same-origin', cache: 'no-store', redirect: 'error' } as const
const path = '/pivot2/api/v1/user/cloud/'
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

async function readProbeFailure(response: Response): Promise<string> {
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

async function readStatus(signal?: AbortSignal): Promise<CloudStatus> {
  const result = await fetch(path + 'status', { ...request, signal })
  if (!result.ok) throw new Error()
  return result.json()
}

function directoryLabel(value: CloudStatus) {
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
  const inFlight = useRef(false)
  const selected = status?.selected
  const verified = !!status?.verified_at && !!selected
  const busy = pending !== null

  useEffect(() => {
    const current = new AbortController()
    void readStatus(current.signal).then(value => {
      if (!current.signal.aborted) setStatus(value)
    }).catch(() => {
      if (!current.signal.aborted) warn('暂时无法读取设置，请刷新或重新登录。')
    }).finally(() => { if (!current.signal.aborted) setPending(null) })
    return () => current.abort()
  }, [])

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

  return <section className="cloud-setup" data-page={page} aria-label="Magpie 云端连接">
    <div className="cloud-setup__body">
      <header>
        {page ? <h1>Magpie</h1> : <h2>主脑模型</h2>}
        {isIntranetHttp() ? <span>设备由内网入口管理</span> :
          <a href="/devices">管理登录设备<ChevronRight size={14} aria-hidden="true"/></a>}
      </header>
      <p>Pivot 已安装，未配置模型也能使用工作台。供应商和账号由你在 Magpie 中管理。</p>
      <div className="cloud-setup__group">
        <details open={status?.catalog_state === 'empty'}>
          <summary>如何配置供应商？</summary>
          <p>请服务器管理员在电脑上进入服务器的私有 Magpie 官方管理页，自行登录或添加供应商。完成后回到这里刷新目录。</p>
          <p>此云端页面未接入管理登录。请勿公开管理端口，也不要在对话里发送密钥或验证码。</p>
        </details>
        <div className="cloud-setup__route">
          <div className="cloud-setup__line"><h3>模型目录</h3>
            <button type="button" disabled={busy} onClick={() => void refresh()}>
              <RefreshCw size={14} aria-hidden="true"/>{pending === 'read' ? '读取中' : '刷新目录'}
            </button>
          </div>
          <p role="status">{status ? directoryLabel(status) : pending === 'read' ? '正在读取设置…' : '状态未确认'}</p>
          {selected && <div className="cloud-setup__saved">
            {verified && <CheckCircle2 aria-hidden="true" size={16}/>}
            <span>{verified ? '已验证文本对话' : '已保存，需重新验证'} · <bdi>{selected}</bdi></span>
          </div>}
          {!!status?.models.length && <>
            <label>选择供应商和模型
              <select value={candidate} disabled={busy} onChange={e => { choose(e.currentTarget.value); warn('') }}>
                <option value="">请选择模型</option>
                {status.models.map(id => <option value={id} key={id}>{id}</option>)}
              </select>
            </label>
            {candidate && <p>将验证 <bdi>{candidate}</bdi>。只发送一次测试文本，可能消耗额度。成功后用于后续对话及对话摘要。</p>}
            <button type="button" className="cloud-setup__confirm" disabled={!candidate || busy}
              onClick={() => void verify()}>{pending === 'verify' ? '正在验证…' : '验证并使用'}</button>
          </>}
          {notice && <p role="alert">{notice}</p>}
        </div>
        <div><h3>Worker 未启用</h3>
          <p>此版本仅验证主脑的文本问答。不会启动服务器上的执行器，也不会创建后台任务。</p>
        </div>
      </div>
    </div>
  </section>
}
