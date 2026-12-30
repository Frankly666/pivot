import { AppearanceSelect } from './appearanceControls'
import { GroupedModelSelect } from './GroupedModelSelect'
import { AgentGuide, type Detection, type Recheck } from './AgentDetection'
import { GUIDES } from './executorCatalog'
import { isLocalTool } from './workerReadiness'
import { useId, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, ChevronDown, Loader2 } from 'lucide-react'
import type { ExecutorProfileDto, ExecutorProfileRequest } from '../../contracts/api'
import { uid } from '../../lib/ids'
import type { KernelTransport } from '../../lib/transport'
import { AgentSetup, setupErrors, type SetupRoute } from './AgentSetup'
import { CATALOG_LABELS } from './executorCatalog'
import ExecutorAgentIcon, { friendlyModelLabel } from './ExecutorAgentIcon'

const effortLabels: Record<string, string> = { low: '低', medium: '中', high: '高' }
const accessLabels: Record<string, string> = { readonly: '只读', worktree: '工作区写入', external: '外部操作' }
const numeric = [
  { key: 'max_concurrent', label: '最大并发', min: 1, max: 32, unit: '1–32' },
  { key: 'timeout_s', label: '超时（秒）', min: 10, max: 7200, unit: '10–7200' },
  { key: 'heartbeat_interval_s', label: '心跳间隔（秒）', min: 1, max: 120, unit: '1–120' },
] as const

function editable(profile: ExecutorProfileDto): ExecutorProfileRequest {
  const { model, fallback_model, effort, enabled, allowed_access, max_concurrent, timeout_s, heartbeat_interval_s } = profile
  return { model, fallback_model, effort, enabled, allowed_access, max_concurrent, timeout_s, heartbeat_interval_s }
}

function modelName(id: string) {
  const name = friendlyModelLabel(id)
  return name === '自定义模型' ? id : name
}

type Props = {
  id: string
  initial: ExecutorProfileDto
  models: string[]
  transport: KernelTransport
  connected: boolean
  open: boolean
  detection?: Detection
  onlineNodes?: number
  setup?: { route: SetupRoute }
  onRecheck?: Recheck
  onToggle: () => void
  onSaved?: (profile: ExecutorProfileDto) => void
  onOpenDailyConfig?: (seed?: string) => void
}

/** Orca AgentCatalogRow interaction, backed by one complete Pivot executor profile.
 * Collapsing the row keeps its unsaved draft. Access remains server-defined. */
export function AgentRow({ id, initial, models, transport, connected, open, detection = {status:'未知',adapter:false,remote:false}, onlineNodes, onToggle, onSaved, onRecheck, setup, onOpenDailyConfig }: Props) {
  const label = CATALOG_LABELS[id] ?? id
  const panelId = useId()
  const errorId = useId()
  const [saved, setSaved] = useState(() => editable(initial))
  const [draft, setDraft] = useState(saved)
  const [busy, setBusy] = useState(false)
  const [connecting, setConnecting] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [connectStatus, setConnectStatus] = useState<{ text: string; error: boolean } | null>(null)
  const pending = useRef(false)
  const wasAdapted = useRef(false)
  if (detection.adapter) wasAdapted.current = true
  if (!connected) wasAdapted.current = false
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved)
  const unavailable = !connected || busy || connecting
  const staleModel = (['model', 'fallback_model'] as const).some((key) =>
    draft[key] !== saved[key] && !models.includes(draft[key]))
  const change = (values: Partial<ExecutorProfileRequest>) => {
    setDraft((previous) => ({ ...previous, ...values }))
    setNotice('')
    setError('')
  }
  async function save(next: ExecutorProfileRequest) {
    if (pending.current || unavailable || staleModel) return
    pending.current = true
    setBusy(true)
    setNotice('')
    setError('')
    try {
      const response = await transport.putExecutorProfile(id, next, uid('cmd'))
      const result = editable(response)
      setSaved(result)
      setDraft(result)
      setNotice('已保存')
      onSaved?.(response)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '保存失败，请重试')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }
  async function quickConnect() {
    if (pending.current || !connected || connecting || !hasAdapter || detection.remote || !detection.managedSetup) return
    pending.current = true
    setConnecting(true)
    setError('')
    setConnectStatus({
      text: detection.installed === false ? `正在安装并接入 ${label}…` : `正在配置并接入 ${label}…`,
      error: false,
    })
    try {
      let currentSaved = saved
      if (!currentSaved.enabled) {
        const enabled = await transport.putExecutorProfile(id, { ...currentSaved, enabled: true }, uid('cmd'))
        currentSaved = editable(enabled)
        setSaved(currentSaved)
        setDraft(currentSaved)
        onSaved?.(enabled)
      }
      const result = await transport.localExecutorSetup([id], uid('cmd'), true, true)
      if (result.ok && (result.stage === 'online_unverified' || result.stage === 'waiting_for_worker')) {
        const since = Date.parse(result.observation_since ?? '')
        const worker = result.worker_id && Number.isFinite(since) ? { id: result.worker_id, since, classId: id } : undefined
        setConnectStatus({
          text: result.stage === 'online_unverified'
            ? `「${label}」已接入，正在等待最新心跳确认。`
            : `「${label}」已配置，正在启动并等待工作机上报…`,
          error: false,
        })
        onRecheck?.(worker)
      } else if (result.stage === 'configuring') {
        setConnectStatus({ text: '正在配置其他任务，请稍后重试。', error: false })
      } else {
        setConnectStatus({ text: setupErrors[result.error ?? ''] ?? '未完成接入，请展开查看安装与授权说明。', error: true })
      }
    } catch (cause) {
      setConnectStatus({ text: cause instanceof Error ? cause.message : '未能接入，请确认在本机主人工作台操作后重试。', error: true })
    } finally {
      pending.current = false
      setConnecting(false)
    }
  }
  const isOnline = Boolean(saved.enabled && onlineNodes && onlineNodes > 0)
  const badgeState = (busy || connecting) ? 'busy' : dirty ? 'dirty' : notice ? 'saved' : isOnline ? 'online' : 'idle'
  const hasAdapter = detection.adapter
  const showSetup = isLocalTool(id) && (hasAdapter || (wasAdapted.current && open && connected))
  const showQuickConnect = !detection.remote && detection.managedSetup === true && hasAdapter && !isOnline
  const detectionText = detection.remote ? detection.status : (!hasAdapter && detection.installed === true) ? '' : detection.status
  const badgeText = connecting ? '接入中…' : busy ? '保存中…' : dirty ? '未保存' : notice || (!saved.enabled ? '已停用' : onlineNodes === undefined ? '' : onlineNodes > 0 ? '在线' : (hasAdapter || (detection.remote && isLocalTool(id))) ? '待接入' : '待适配')
  const badgeTitle = saved.enabled && onlineNodes && onlineNodes > 0 ? `${onlineNodes} 台设备在线`
    : !detection.remote && !hasAdapter && detection.installed === true ? '已检测到本机命令，但当前尚未内置适配器'
      : undefined
  const saveDisabledReason = unavailable ? (!connected ? '控制面连接中断' : '正在保存') : !dirty ? '没有未保存的更改' : staleModel ? '请先选择可用模型' : undefined
  return (
    <div className="agent-row" data-agent={id} data-expanded={open} data-enabled={saved.enabled} data-busy={busy || undefined}>
      <div className="agent-row-head">
        <button type="button" className="agent-row__toggle" aria-controls={panelId} aria-expanded={open} onClick={onToggle}>
          <span className="agent-icon" aria-hidden="true"><ExecutorAgentIcon executorClass={id} size={20} /></span>
          <span className="agent-identity">
            <strong>{label}</strong>
            <small>{GUIDES[id]?.use}</small>
            <small title={saved.model}>{modelName(saved.model)} · 思考强度 {effortLabels[saved.effort] ?? saved.effort} · 并发 {saved.max_concurrent} · 超时 {saved.timeout_s}s</small>
          </span>
          {detectionText && <span className="agent-detection">{detectionText}</span>}
          <span className={`agent-row-badge${dirty ? ' is-dirty' : notice ? ' is-saved' : saved.enabled && onlineNodes ? ' is-online' : ''}`}
            data-state={badgeState} title={badgeTitle} role="status">
            {badgeText}
          </span>
        </button>
        {showQuickConnect && (
          <button
            type="button"
            className="agent-quick-connect"
            data-agent-connect={id}
            disabled={!connected || connecting || busy || dirty || (id !== 'cursor' && !models.includes(saved.model))}
            title={dirty ? '请先保存或撤销更改' : id !== 'cursor' && !models.includes(saved.model) ? '请先刷新模型目录并选择可用模型' : detection.installed === false ? `安装并接入 ${label}` : `一键接入 ${label}`}
            onClick={(event) => { event.stopPropagation(); void quickConnect() }}
          >
            {connecting && <Loader2 size={13} className="animate-spin" aria-hidden="true" />}
            <span>{connecting ? (detection.installed === false ? '安装中…' : '接入中…') : '一键接入'}</span>
          </button>
        )}
        <button type="button" className="agent-switch" role="switch" aria-label={label + ' 启用状态'}
          aria-checked={saved.enabled} disabled={unavailable || dirty} aria-busy={busy}
          title={dirty ? '请先保存或撤销更改' : !connected ? '控制面连接中断' : (saved.enabled ? '停用' : '启用')}
          onClick={() => void save({ ...saved, enabled: !saved.enabled })}><span /></button>
        <button type="button" className="agent-expand" aria-label={(open ? '收起 ' : '配置 ') + label}
          aria-expanded={open} aria-controls={panelId} onClick={onToggle}><ChevronDown size={16} /></button>
      </div>
      {connectStatus && !(isOnline && !connectStatus.error) && (
        <p className={`agent-row__notice${connectStatus.error ? ' is-error' : ''}`} role={connectStatus.error ? 'alert' : 'status'}>
          {connectStatus.error ? <AlertCircle size={14} aria-hidden="true" /> : <CheckCircle2 size={14} aria-hidden="true" />}
          <span>{connectStatus.text}</span>
        </p>
      )}
      {error && <p className="agent-row__error" id={errorId} role="alert"><AlertCircle size={16} aria-hidden="true" />{error}</p>}
      <div id={panelId} hidden={!open} className="agent-options" aria-label={`${label} 配置`}>
        {open && <AgentGuide id={id} detection={detection}/>}
        <form onSubmit={(event) => { event.preventDefault(); void save(draft) }}>
          <fieldset disabled={busy}>
            <div className="agent-fields">
              {(['model', 'fallback_model'] as const).map((key) => (
                <div className="agent-field" key={key}><span>{key === 'model' ? '执行模型' : '备用模型'}</span>
                  <GroupedModelSelect
                    role="worker"
                    ariaLabel={key === 'model' ? '执行模型' : '备用模型'}
                    value={draft[key]}
                    disabled={!models.length || busy}
                    models={[...new Set([saved[key], draft[key], ...models].filter(Boolean))]}
                    onChange={(value) => change({ [key]: value })}
                  />
                </div>
              ))}
              <label>思考强度
                <AppearanceSelect ariaLabel="思考强度" value={draft.effort} disabled={busy}
                  options={Object.entries(effortLabels).map(([value, label]) => ({ value, label }))}
                  onChange={(effort) => change({ effort })}
                />
              </label>
              {numeric.map(({ key, label, min, max, unit }) => (
                <label key={key}>{label}
                  <input type="number" required min={min} max={max} value={draft[key] || ''}
                    inputMode="numeric" title={`范围 ${unit}`}
                    onChange={(e) => change({ [key]: Number(e.target.value) })} />
                  <small className="agent-fields__hint">范围 {unit}</small>
                </label>
              ))}
            </div>
            {(!models.length || staleModel) && <p className="agent-fields__note">请在上方刷新模型目录，再选择可用模型。</p>}
            <div className="agent-line agent-save">
              <span>任务权限 · {saved.allowed_access.map((key) => accessLabels[key] ?? key).join('、')}</span>
              {onOpenDailyConfig && (
                <button
                  type="button"
                  className="agent-daily-link"
                  data-agent-quick-config={id}
                  aria-label={`对话协助配置 ${label}`}
                  onClick={() => onOpenDailyConfig(`检查并帮我配置 ${label}（${id}）：查看当前模型、思考强度、并发和接入状态，并给出可确认的变更建议。`)}
                >
                  对话协助
                </button>
              )}
              {dirty && <button type="button" onClick={() => change(saved)}>撤销更改</button>}
              <button type="submit" disabled={unavailable || !dirty || staleModel}
                title={dirty || unavailable ? saveDisabledReason : undefined}
                aria-busy={busy}>{busy ? '保存中…' : '保存配置'}</button>
            </div>
          </fieldset>
        </form>
        <fieldset disabled={!open || dirty || unavailable || !saved.enabled}>
          {showSetup && (
            <AgentSetup activeClass={id} profile={saved} transport={transport} setup={setup} visible={open}
              localReady={!detection.remote && detection.adapter && detection.managedSetup === true}
              managedOnline={detection.managedOnline} modelReady={id === 'cursor' || models.includes(saved.model)} onRecheck={onRecheck} />
          )}
          {showSetup && (!saved.enabled || dirty) && (
            <p className="agent-setup-hint">
              {!saved.enabled ? '启用该执行器后，可进行本机配置或生成远程接入说明。' : '请先保存或撤销上方配置更改，再接入执行节点。'}
            </p>
          )}
        </fieldset>
      </div>
    </div>
  )
}
