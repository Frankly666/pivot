import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { CheckCircle2, ExternalLink, RefreshCw, Wand2 } from 'lucide-react'
import type { ExecutorProfileDto, ExecutorProfileRequest, WorkerNodeDto } from '../../contracts/api'
import type { DailyMode } from '../../contracts/daily'
import { hasNativeMagpie } from '../../lib/cloud'
import { KernelTransport, requestCloudSetup } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { readProbeFailure, readStatus, type CloudStatus } from './CloudSetup'
import { EXECUTOR_CATALOG } from './executorCatalog'
import { IntranetAgentCard } from './IntranetAgentCard'
import { IntranetHostSection } from './IntranetHostSection'
import { nodeIssue } from './workerReadiness'
import './intranet-agent-hub.css'

export interface IntranetAgentHubProps {
  readonly view: ScreenProps['view']
  readonly dispatch: Pick<ScreenProps['dispatch'], 'refreshModels' | 'observeWorkers' | 'toggleWorker'>
  readonly transport?: KernelTransport
  readonly onOpenMagpie?: () => void
  readonly onOpenDailyConfig?: (seed?: string, mode?: DailyMode) => void
}

function commandId(): string {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function onlineVersionMap(workers: readonly WorkerNodeDto[]): ReadonlyMap<string, string> {
  const map = new Map<string, string>()
  const now = Date.now()
  for (const worker of workers) {
    if (worker.revoked || worker.paused || nodeIssue(worker, now)) continue
    for (const [key, val] of Object.entries(worker.labels ?? {})) {
      if (!key.startsWith('executor:') || typeof val !== 'string' || !val || val === 'unavailable') continue
      const id = key.slice('executor:'.length)
      if (!map.has(id)) map.set(id, val)
    }
  }
  return map
}

export function IntranetAgentHub({ view, dispatch, transport: injected, onOpenMagpie, onOpenDailyConfig }: IntranetAgentHubProps) {
  const fallback = useMemo(() => new KernelTransport(), [])
  const transport = injected ?? fallback
  const [cloud, setCloud] = useState<CloudStatus>()
  const [candidate, setCandidate] = useState('')
  const [verifying, setVerifying] = useState(false)
  const [modelNotice, setModelNotice] = useState('')
  const [modelError, setModelError] = useState(false)
  const [profiles, setProfiles] = useState<Record<string, ExecutorProfileDto>>({})
  const [workers, setWorkers] = useState<readonly WorkerNodeDto[]>(view.workers ?? [])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [expanded, setExpanded] = useState<string | null>(null)
  const [savingId, setSavingId] = useState<string | null>(null)
  const [saveStates, setSaveStates] = useState<Record<string, { state: 'idle' | 'saved' | 'error'; error: string }>>({})
  const inFlight = useRef(false)

  const refreshAll = useCallback(async () => {
    setLoading(true)
    setLoadError('')
    try {
      const [statusRes, profileRes, workerRes] = await Promise.allSettled([
        readStatus(),
        transport.fetchExecutorProfiles(true),
        transport.fetchWorkers(),
      ])
      if (statusRes.status === 'fulfilled') setCloud(statusRes.value)
      if (profileRes.status === 'fulfilled') setProfiles(profileRes.value.profiles)
      else setLoadError('未能读取 Agent 配置。')
      if (workerRes.status === 'fulfilled') {
        setWorkers(workerRes.value)
        dispatch.observeWorkers?.(workerRes.value)
      }
    } finally {
      setLoading(false)
    }
  }, [transport, dispatch])

  useEffect(() => {
    void refreshAll()
  }, [refreshAll])

  async function verifyModel() {
    if (inFlight.current || !candidate || verifying) return
    inFlight.current = true
    setVerifying(true)
    setModelNotice('')
    setModelError(false)
    try {
      const res = await requestCloudSetup('verify', { model: candidate, confirm: 'test-and-select' })
      if (!res.ok) {
        setModelError(true)
        setModelNotice(res.status === 422 ? await readProbeFailure(res)
          : res.status === 429 ? '刚刚已验证过，请稍后再试。'
            : res.status === 403 ? '登录已失效，请重新登录。'
              : '未确认验证结果，请刷新重试。')
        return
      }
      await dispatch.refreshModels()
      const latest = await readStatus().catch(() => undefined)
      if (latest) setCloud(latest)
      setModelNotice('已验证并设为默认主脑模型。')
      setCandidate('')
    } catch {
      setModelError(true)
      setModelNotice('连接中断，请刷新后重试。')
    } finally {
      inFlight.current = false
      setVerifying(false)
    }
  }

  async function saveProfile(id: string, patch: Partial<ExecutorProfileRequest>) {
    const current = profiles[id]
    if (!current) return
    const next: ExecutorProfileRequest = {
      model: patch.model ?? current.model,
      fallback_model: patch.fallback_model ?? current.fallback_model,
      allowed_access: patch.allowed_access ?? current.allowed_access,
      max_concurrent: patch.max_concurrent ?? current.max_concurrent,
      timeout_s: patch.timeout_s ?? current.timeout_s,
      effort: patch.effort ?? current.effort,
      heartbeat_interval_s: patch.heartbeat_interval_s ?? current.heartbeat_interval_s,
      enabled: patch.enabled ?? current.enabled,
    }
    setSavingId(id)
    setSaveStates((prev) => ({ ...prev, [id]: { state: 'idle', error: '' } }))
    try {
      const saved = await transport.putExecutorProfile(id, next, commandId())
      setProfiles((prev) => ({ ...prev, [id]: saved }))
      setSaveStates((prev) => ({ ...prev, [id]: { state: 'saved', error: '' } }))
    } catch (err) {
      setSaveStates((prev) => ({
        ...prev,
        [id]: { state: 'error', error: err instanceof Error ? err.message : '保存失败。' },
      }))
    } finally {
      setSavingId(null)
    }
  }

  async function toggleWorker(id: string, paused: boolean) {
    await dispatch.toggleWorker(id, paused)
    const fresh = await transport.fetchWorkers().catch(() => undefined)
    if (fresh) {
      setWorkers(fresh)
      dispatch.observeWorkers?.(fresh)
    }
  }

  const versions = useMemo(() => onlineVersionMap(workers), [workers])
  const models = cloud?.models ?? []
  const orderedAgents = useMemo(() => {
    return [...EXECUTOR_CATALOG].sort((a, b) => Number(versions.has(b.id)) - Number(versions.has(a.id)))
  }, [versions])
  const readyCount = EXECUTOR_CATALOG.filter((entry) => versions.has(entry.id)).length

  return (
    <div className="iah" data-intranet-agent-hub="">
      <section className="iah__card" aria-label="主脑模型">
        <div className="iah__head">
          <div className="iah__title-wrap">
            <div className="iah__title-row">
              <h2>主脑模型</h2>
              {cloud?.selected && (
                <span className={`iah__pill${cloud.verified_at ? ' iah__pill--ok' : ' iah__pill--warn'}`}>
                  {cloud.verified_at && <CheckCircle2 size={12} aria-hidden="true" />}
                  {cloud.verified_at ? `已验证 · ${cloud.selected}` : `待验证 · ${cloud.selected}`}
                </span>
              )}
            </div>
            <p>所有官方 Agent 默认共用本机 Magpie 模型网关；供应商与账号在 Magpie 官方工作台里统一管理。</p>
          </div>
          <div className="iah__actions">
            {onOpenDailyConfig && (
              <button type="button" className="iah__btn iah__btn--primary" onClick={() => onOpenDailyConfig(undefined, 'codex')}>
                <Wand2 size={14} aria-hidden="true" />
                一键对话配置
              </button>
            )}
            {hasNativeMagpie() && onOpenMagpie && (
              <button type="button" className="iah__btn" onClick={onOpenMagpie}>
                管理供应商（Magpie）
                <ExternalLink size={13} aria-hidden="true" />
              </button>
            )}
            <button type="button" className="iah__btn" disabled={loading} onClick={() => void refreshAll()}>
              <RefreshCw size={14} aria-hidden="true" />
              {loading ? '刷新中…' : '刷新'}
            </button>
          </div>
        </div>

        <div className="iah__model-row">
          <select
            className="iah__select"
            aria-label="选择主脑模型"
            value={candidate}
            disabled={verifying || !models.length}
            onChange={(e) => { setCandidate(e.currentTarget.value); setModelNotice('') }}
          >
            <option value="">{models.length ? '选择要验证并切换的模型…' : '暂无可用模型，请先在 Magpie 添加供应商'}</option>
            {models.map((id) => <option key={id} value={id}>{id}</option>)}
          </select>
          <button
            type="button"
            className="iah__btn iah__btn--primary"
            disabled={!candidate || verifying}
            onClick={() => void verifyModel()}
          >
            {verifying ? '验证中…' : '验证并使用'}
          </button>
        </div>
        {modelNotice && (
          <p className={`iah__notice${modelError ? ' iah__notice--error' : ''}`} role={modelError ? 'alert' : 'status'}>
            {modelNotice}
          </p>
        )}
      </section>

      <section className="iah__card" aria-label="官方 Agent">
        <div className="iah__head">
          <div className="iah__title-wrap">
            <div className="iah__title-row">
              <h2>官方 Agent</h2>
              <span className={`iah__pill${readyCount > 0 ? ' iah__pill--ok' : ''}`} data-ready-count={readyCount}>
                <i className="iah__dot" aria-hidden="true" />
                {`已就绪 ${readyCount} / ${EXECUTOR_CATALOG.length}`}
              </span>
            </div>
            <p>原生直连 Claude Code / Codex / Pi / Cursor，并通过标准 ACP 协议统一接入 Gemini CLI / OpenCode / Goose。</p>
          </div>
        </div>

        {loadError && <p className="iah__notice iah__notice--error" role="alert">{loadError}</p>}

        <div className="iah__agents">
          {orderedAgents.map((entry) => {
            const profile = profiles[entry.id]
            if (!profile) return null
            const status = saveStates[entry.id] ?? { state: 'idle' as const, error: '' }
            return (
              <IntranetAgentCard
                key={entry.id}
                entry={entry}
                profile={profile}
                onlineVersion={versions.get(entry.id) ?? null}
                models={models}
                expanded={expanded === entry.id}
                saving={savingId === entry.id}
                saveState={status.state}
                saveError={status.error}
                onToggleExpand={() => setExpanded((cur) => cur === entry.id ? null : entry.id)}
                onSave={(patch) => void saveProfile(entry.id, patch)}
                onQuickConfig={onOpenDailyConfig ? () => onOpenDailyConfig(
                  versions.has(entry.id)
                    ? `检查并优化 ${entry.label}（${entry.id}）的模型、思考强度和并发配置，并给出可确认的变更建议。`
                    : `帮我检查并配置 ${entry.label}（${entry.id}）：先运行命令确认本机环境与 CLI 状态，给出安装或启用步骤并协助配置。`,
                  'codex',
                ) : undefined}
              />
            )
          })}
          {!loading && Object.keys(profiles).length === 0 && !loadError && (
            <p className="iah__notice">暂未读取到 Agent 档案。</p>
          )}
        </div>
      </section>

      <IntranetHostSection workers={workers} transport={transport} onToggleWorker={toggleWorker} />
    </div>
  )
}
