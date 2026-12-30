import { useEffect, useRef, useState } from 'react'
import { ChevronRight, RefreshCw, RotateCcw } from 'lucide-react'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import { KernelTransport } from '../../lib/transport'
import { setExtensionEnabled, syncExtensionStates } from '../../registry/extensions'
import type { ScreenProps } from '../../registry/types'
import { PageNotice, PluginState } from '../shared/PluginPage'
import { pushStatusToast } from '../../ui/CraftToast'
import { useFullTurnSpin } from '../../ui/waitingMotion'
import '../capabilities/marketplace.css'
import './library.css'

type HostData = Awaited<ReturnType<KernelTransport['fetchHostPlugins']>>
type ExtensionItem = NonNullable<HostData['extensions']>[number]

const BUILTIN_DESCRIPTIONS: Readonly<Record<string, string>> = {
  capabilities: '能力目录、Skill 与 MCP 挂载引擎',
  'core-loops': '任务调度主循环、终端会话与本地 Worker 运行时',
  executors: '执行器探测、模型配置与编排路由',
  feedback: '反馈上报与问题收集接口',
  schedules: '定时任务触发与持久化调度器',
  takeover: '人工接管、审批拦截与状态恢复',
}

export function ExtensionConfigForm({ ext, busy, onSave }: {
  readonly ext: ExtensionItem
  readonly busy: boolean
  readonly onSave: (extId: string, values: Record<string, unknown>) => Promise<void>
}) {
  const schema = ext.config_schema ?? []
  const [draft, setDraft] = useState<Record<string, unknown>>(() => ({ ...(ext.config ?? {}) }))
  useEffect(() => { setDraft({ ...(ext.config ?? {}) }) }, [ext.config])
  if (!schema.length) return null
  return (
    <div className="pl-ext-form" data-ext-config-form={ext.id}>
      {schema.map(field => {
        const value = draft[field.key] ?? field.default
        return (
          <label key={field.key} className="pl-ext-field">
            <span className="pl-ext-field__label" title={field.description}>{field.label}</span>
            {field.type === 'bool' ? (
              <span className="pl-ext-check-wrap">
                <input
                  type="checkbox"
                  className="pl-ext-check"
                  checked={Boolean(value)}
                  onChange={e => setDraft(prev => ({ ...prev, [field.key]: e.target.checked }))}
                />
                {field.description && <small>{field.description}</small>}
              </span>
            ) : (
              <input
                className="pl-ext-input"
                type={field.type === 'int' || field.type === 'float' ? 'number' : 'text'}
                value={String(value ?? '')}
                onChange={e => {
                  const raw = e.target.value
                  const next = field.type === 'int' ? Number.parseInt(raw || '0', 10)
                    : field.type === 'float' ? Number.parseFloat(raw || '0') : raw
                  setDraft(prev => ({ ...prev, [field.key]: Number.isNaN(next) ? field.default : next }))
                }}
              />
            )}
          </label>
        )
      })}
      <div className="pl-ext-actions">
        <button type="button" className="p2p-btn p2p-btn--primary"
          disabled={busy} onClick={() => void onSave(ext.id, draft)}>
          保存配置
        </button>
      </div>
    </div>
  )
}

export function HostExtensionsPanel({ api }: { readonly api: KernelTransport }) {
  const [data, setData] = useState<HostData | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(true)
  const [acting, setActing] = useState<string | null>(null)
  const [rev, refresh] = useState(0)
  const refreshSpin = useFullTurnSpin(busy, 640)
  const manualRefresh = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    setError('')
    api.fetchHostPlugins(controller.signal)
      .then(res => {
        if (!controller.signal.aborted) {
          setData(res)
          syncExtensionStates(res.extensions ?? [])
        }
      })
      .catch(err => { if (!controller.signal.aborted) setError(err instanceof Error ? err.message : '读取功能扩展失败') })
      .finally(() => { if (!controller.signal.aborted) setBusy(false) })
    return () => controller.abort()
  }, [api, rev])
  useEffect(() => {
    if (!busy && manualRefresh.current) { manualRefresh.current = false; pushStatusToast('功能扩展已刷新', 'ok', 2600) }
  }, [busy])

  async function onToggle(extId: string, nextEnabled: boolean) {
    setActing(extId); setError(''); setNotice('')
    try {
      await api.toggleHostExtension(extId, nextEnabled)
      setExtensionEnabled(extId, nextEnabled)
      setNotice(`扩展 ${extId} 已${nextEnabled ? '启用' : '停用'}`)
      refresh(n => n + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : '切换扩展状态失败')
    } finally { setActing(null) }
  }

  async function onReload(extId: string) {
    setActing(extId); setError(''); setNotice('')
    try {
      const res = await api.reloadHostExtension(extId)
      setExtensionEnabled(extId, res.enabled)
      setNotice(`扩展 ${extId} 已零重启热重载`)
      refresh(n => n + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : '热重载失败')
    } finally { setActing(null) }
  }

  async function onSaveConfig(extId: string, values: Record<string, unknown>) {
    setActing(extId); setError(''); setNotice('')
    try {
      await api.updateHostExtensionConfig(extId, values)
      setNotice(`扩展 ${extId} 配置已保存`)
      refresh(n => n + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存扩展配置失败')
    } finally { setActing(null) }
  }

  const extensions = data?.extensions ?? []
  const plugins = data?.plugins ?? []

  return (
    <div className="mp-stack" data-host-extensions="">
      <div className="pl-bar">
        <span className="pl-count">
          {data ? `已安装 ${extensions.length} 个目录扩展 · 系统内置 ${plugins.length} 个模块` : '工作区功能扩展状态'}
        </span>
        <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon pl-action pl-icon"
          aria-label="刷新功能扩展" disabled={busy} onClick={() => { manualRefresh.current = true; refreshSpin.trigger(); refresh(n => n + 1) }}>
          <RefreshCw aria-hidden size={16} className={refreshSpin.spinning ? 'craft-spin-turn' : undefined} />
        </button>
      </div>
      {notice && <PageNotice tone="ok" role="status">{notice}</PageNotice>}
      {error && <PageNotice tone="danger" role="alert">{error}</PageNotice>}
      {busy && !data && <PluginState variant="loading" compact title="正在读取功能扩展…" />}
      {data && (
        <>
          {(data.diagnostics ?? []).map((diag, idx) => (
            <PageNotice key={`${diag.name}-${idx}`} tone="danger" role="alert">
              扩展 {diag.name} 加载失败（已隔离）：{diag.error}
            </PageNotice>
          ))}
          {extensions.length > 0 ? (
            <div className="pl-list">
              {extensions.map(ext => (
                <details key={`ext-${ext.id}`} data-dropin-extension={ext.id}>
                  <summary>
                    <span className="pl-info">
                      <span className="pl-info__head"><strong>{ext.name}</strong><code>v{ext.version}</code></span>
                      <span>{ext.description || ext.id}</span>
                    </span>
                    <button type="button" className="p2p-btn p2p-btn--ghost" disabled={acting === ext.id}
                      title="零重启重新加载扩展代码" onClick={e => { e.preventDefault(); e.stopPropagation(); void onReload(ext.id) }}>
                      <RotateCcw size={13} aria-hidden />热重载
                    </button>
                    <button type="button" className="p2p-btn p2p-btn--ghost" disabled={acting === ext.id}
                      onClick={e => { e.preventDefault(); e.stopPropagation(); void onToggle(ext.id, !ext.enabled) }}>
                      {ext.enabled ? '停用' : '启用'}
                    </button>
                    <ChevronRight aria-hidden size={16} />
                  </summary>
                  <div className="pl-details">
                    <dl>
                      <dt>扩展标识</dt><dd>{ext.id}</dd>
                      <dt>状态</dt><dd>{ext.enabled ? '已启用' : '已停用'}</dd>
                      <dt>能力形态</dt><dd>{[ext.has_backend && '后端', ext.has_frontend && '前端'].filter(Boolean).join(' + ') || '仅清单'}</dd>
                    </dl>
                    <ExtensionConfigForm ext={ext} busy={acting === ext.id} onSave={onSaveConfig} />
                  </div>
                </details>
              ))}
            </div>
          ) : (
            <PageNotice tone="neutral" role="status">
              当前未安装目录扩展。如需无改内核扩展页面或后端接口，可在工作区运行 <code>./pivot plugin new my-extension</code>，支持零重启热重载与配置表单。
            </PageNotice>
          )}
          <details className="mp-section-box mp-disclosure-panel">
            <summary>
              <ChevronRight size={14} className="mp-disclosure__chev" aria-hidden />
              <span>系统内置运行时（开发者诊断）</span>
            </summary>
            {plugins.length > 0 ? (
              <div className="pl-list">
                {plugins.map(plugin => (
                  <details key={plugin.name} data-host-plugin={plugin.name}>
                    <summary>
                      <span className="pl-info">
                        <span className="pl-info__head"><strong>{plugin.name}</strong></span>
                        <span>{BUILTIN_DESCRIPTIONS[plugin.name] ?? '系统内置运行模块'}</span>
                      </span>
                      <span className="pl-access">已挂载</span>
                      <ChevronRight aria-hidden size={16} />
                    </summary>
                    <div className="pl-details">
                      <dl>
                        <dt>提供服务</dt><dd>{(plugin.provides ?? []).join('、') || '无'}</dd>
                        <dt>依赖项</dt><dd>{(plugin.requires ?? []).join('、') || '无'}</dd>
                      </dl>
                    </div>
                  </details>
                ))}
              </div>
            ) : <p className="pl-count">暂无内置运行时记录。</p>}
          </details>
        </>
      )}
    </div>
  )
}

export default function HostExtensionsSettingsPane(props: Partial<ScreenProps>) {
  const api = useSharedTransport(props.transport)
  return (
    <div className="plugin-library pl-settings-pane">
      <div className="pl-heading pl-settings-pane__head">
        <p>管理工作区自定义 <code>plugin.toml</code> 目录扩展；任务插件、MCP 与 Skill 请在左侧「插件」页面管理。</p>
      </div>
      <HostExtensionsPanel api={api} />
    </div>
  )
}
