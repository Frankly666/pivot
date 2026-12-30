import { useEffect, useId, useRef, useState } from 'react'
import { AlertCircle, RefreshCw } from 'lucide-react'
import { requestRelease } from '../../lib/transport'
import { useFullTurnSpin } from '../../ui/waitingMotion'
import './release-status.css'

interface Identity {
  readonly version: string
  readonly build_id: string
}
interface Finding {
  readonly code: string
  readonly plugin: string | null
}
export interface ReleasePreview {
  readonly state: 'unconfigured' | 'unchecked' | 'current' | 'available' | 'blocked'
  readonly current: Identity | null
  readonly target: Identity | null
  readonly checked_at: string | null
  readonly valid_until: string | null
  readonly findings: readonly Finding[]
}

const EMPTY: ReleasePreview = {
  state: 'unchecked', current: null, target: null, checked_at: null, valid_until: null, findings: [],
}
const TOKEN = /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}$/
const LABELS: Record<string, string> = {
  compatibility_unknown: '此版本未提供可核验的插件兼容说明。',
  migration_required: '数据库或 Worker 协议有变化，需要单独迁移。',
  platform_incompatible: '此发布包不适用于当前系统或更新器。',
  release_identity_conflict: '发布编号和当前记录不一致。',
  plugin_inventory_unknown: '无法确认当前已启用的插件。',
  plugin_builtin_collision: '与目标版本内置插件重名。',
  plugin_api_unsupported: '目标版本未声明支持此插件接口。',
  plugin_runner_unsupported: '目标版本未声明支持此插件执行器。',
  plugin_renderer_unsupported: '目标版本未声明支持此插件界面。',
  plugin_followup_missing: '目标版本缺少此插件依赖的后续插件。',
}

function validIdentity(value: unknown): Identity | null {
  if (!value || typeof value !== 'object') return null
  const identity = value as Partial<Identity>
  return typeof identity.version === 'string' && TOKEN.test(identity.version) &&
    typeof identity.build_id === 'string' && TOKEN.test(identity.build_id)
    ? { version: identity.version, build_id: identity.build_id } : null
}

function readPreview(value: unknown): ReleasePreview {
  if (!value || typeof value !== 'object') return EMPTY
  const data = value as Partial<ReleasePreview>
  const current = validIdentity(data.current)
  const target = validIdentity(data.target)
  const checked_at = typeof data.checked_at === 'string' && Number.isFinite(Date.parse(data.checked_at))
    ? data.checked_at : null
  const valid_until = typeof data.valid_until === 'string' && Date.parse(data.valid_until) > Date.now()
    ? data.valid_until : null
  const state = data.state
  if (!current || !checked_at || !valid_until || !state || !['current', 'available', 'blocked'].includes(state)) {
    return { ...EMPTY, current, state: data.state === 'unconfigured' ? 'unconfigured' : 'unchecked' }
  }
  if (state !== 'current' && !target) return { ...EMPTY, current }
  const findings = Array.isArray(data.findings)
    ? (data.findings as readonly Finding[]).filter((item) => item && typeof item.code === 'string'
      && (item.plugin === null || (typeof item.plugin === 'string' && TOKEN.test(item.plugin)))).slice(0, 50)
    : []
  return { state, current, target, checked_at, valid_until, findings }
}

export function ReleaseStatusPanel({ preview, webBuild, failed = false, loading = false, onRetry }: {
  readonly preview: ReleasePreview
  readonly webBuild?: string
  readonly failed?: boolean
  readonly loading?: boolean
  readonly onRetry?: () => void
}) {
  const heading = useId()
  const panel = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const retrySpin = useFullTurnSpin(loading, 640)
  const checkedLabel = preview.checked_at
    ? new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(preview.checked_at))
    : undefined
  const showDetails = (preview.state === 'available' || preview.state === 'blocked') && !!preview.target
  const showNote = loading || failed || preview.state !== 'unchecked'
  const note = loading ? '正在检查版本'
    : failed ? '版本状态未确认'
    : preview.state === 'current' ? '已是当前版本'
      : preview.state === 'available' ? '有新版本'
        : preview.state === 'blocked' ? '暂不可更新'
          : preview.state === 'unconfigured' ? '未配置检查' : '尚未检查'
  const tone = preview.state === 'current' ? 'ok'
    : preview.state === 'available' || failed ? 'wait'
      : preview.state === 'blocked' ? 'danger' : 'neutral'
  return (
    <div className="pivot-release p2-release" data-state={failed ? 'failed' : preview.state} aria-label="Pivot 版本">
      <span className="p2-release__identity-line">
        <span className="pivot-release__identity" title={preview.current ? `Pivot ${preview.current.version}` : undefined}>
          {preview.current ? `Pivot ${preview.current.version}` : 'Pivot · 构建未标记'}
        </span>
        {webBuild && preview.current && webBuild !== preview.current.build_id && TOKEN.test(webBuild) &&
          <span className="pivot-release__shell" title="检测到新版本界面，刷新页面即可同步">界面待刷新</span>}
      </span>
      {showNote && (
        <span className="pivot-release__note" data-tone={tone} title={checkedLabel}>
          <i className="p2-release__dot" aria-hidden="true" />
          {note}
        </span>
      )}
      {failed && onRetry && (
        <button type="button" className="p2-release__retry" onClick={() => { retrySpin.trigger(); onRetry() }}>
          <RefreshCw size={16} className={retrySpin.spinning ? 'craft-spin-turn' : undefined} aria-hidden="true" />重试
        </button>
      )}
      {showDetails && (
        <>
          <button type="button" ref={trigger} className="pivot-release__details"
            onClick={() => panel.current?.showModal()}>查看详情</button>
          <dialog ref={panel} className="pivot-release__panel p2-release__panel" aria-labelledby={heading}
            onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}
            onClose={() => trigger.current?.focus()}>
            <div className="p2-release__panel-head">
              <span className={`p2-release__panel-icon${preview.state === 'blocked' ? ' is-blocked' : ''}`} aria-hidden="true">
                <AlertCircle size={16} />
              </span>
              <h2 id={heading}>版本兼容预检</h2>
            </div>
            <p>当前 {preview.current?.version}，候选 {preview.target?.version}。</p>
            {checkedLabel && <p className="p2-release__time">检查于 <time dateTime={preview.checked_at ?? undefined}>{checkedLabel}</time></p>}
            {preview.state === 'blocked' ? (
              <>
                <p>此版本暂不能升级。以下项目需要先确认：</p>
                {!!preview.findings.length && <ul className="p2-release__findings">
                  {preview.findings.map(({ code, plugin }, index) =>
                    <li key={`${code}:${plugin ?? ''}:${index}`}>
                      {plugin && <strong>{plugin}：</strong>}
                      {Object.hasOwn(LABELS, code) ? LABELS[code] : '仍有未验证的兼容项。'}
                    </li>)}
                </ul>}
              </>
            ) : <p>已通过插件声明预检，尚未验证运行兼容性。此处不会安装或重启。</p>}
            <form method="dialog"><button type="submit" className="pivot-release__details">关闭</button></form>
          </dialog>
        </>
      )}
    </div>
  )
}

export function ReleaseStatus() {
  const [preview, setPreview] = useState<ReleasePreview>(EMPTY)
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(true)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const abort = new AbortController()
    const request = requestRelease(abort.signal)
    if (!request) {
      setLoading(false)
      return
    }
    setLoading(true)
    setFailed(false)
    void request
      .then(async response => {
        if (!response.ok) throw new Error('status unavailable')
        if (response.ok && !abort.signal.aborted) {
          setPreview(readPreview(await response.json()))
          setFailed(false)
        }
      })
      .catch(() => {
        // The app can run without a managed update lane; keep the last preview visible.
        if (!abort.signal.aborted) setFailed(true)
      })
      .finally(() => { if (!abort.signal.aborted) setLoading(false) })
    return () => abort.abort()
  }, [attempt])
  useEffect(() => {
    if (!preview.valid_until) return
    const timer = window.setTimeout(
      () => setPreview({ ...EMPTY, current: preview.current }),
      Math.max(0, Date.parse(preview.valid_until) - Date.now()),
    )
    return () => window.clearTimeout(timer)
  }, [preview.current, preview.valid_until])
  const webBuild: unknown = import.meta.env?.VITE_PIVOT_BUILD_ID
  return <ReleaseStatusPanel preview={preview} webBuild={typeof webBuild === 'string' ? webBuild : undefined}
    failed={failed} loading={loading} onRetry={failed ? () => setAttempt(value => value + 1) : undefined} />
}
