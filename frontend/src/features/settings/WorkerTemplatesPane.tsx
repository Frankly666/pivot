import { useCallback, useEffect, useState } from 'react'
import { Bot, ChevronDown, ChevronRight, Plus, RotateCcw, Trash2 } from 'lucide-react'
import type { CapabilityView } from '../../contracts/capabilities'
import type { WorkerTemplateDto, WorkerTemplateWrite } from '../../contracts/workerTemplates'
import { isRestrictedCloud } from '../../lib/cloud'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import type { ScreenProps } from '../../registry/types'
import { PageNotice, PluginPage, PluginState, StatusDot } from '../../plugins/shared/PluginPage'
import { WorkerTemplateEditor } from './WorkerTemplateEditor'
import '../../plugins/capabilities/capabilities.css'

const TIER_LABELS: Readonly<Record<string, string>> = {
  readonly: '只读',
  worktree: '工作区改代码',
  external: '外部操作',
}

function errorText(err: unknown): string {
  return err instanceof Error && err.message.trim() ? err.message : '操作失败，请重试。'
}

export default function WorkerTemplatesPane(props: Partial<ScreenProps>) {
  const api = useSharedTransport(props.transport)
  const restricted = isRestrictedCloud()
  const [templates, setTemplates] = useState<WorkerTemplateDto[]>()
  const [capabilities, setCapabilities] = useState<CapabilityView[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)
  const [openKey, setOpenKey] = useState('')

  const load = useCallback(async (signal?: AbortSignal) => {
    setError('')
    const rows = await api.workerTemplates(false, signal)
    let caps: CapabilityView[] = []
    try {
      const capRows = await api.capabilities(false, signal)
      if (Array.isArray(capRows)) caps = capRows
    } catch {
      // Keep template management usable even if capability listing fails temporarily.
    }
    if (!signal?.aborted) {
      setTemplates(Array.isArray(rows) ? rows : [])
      setCapabilities(caps)
    }
  }, [api])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal).catch((err) => {
      if (!controller.signal.aborted) setError(errorText(err))
    })
    return () => controller.abort()
  }, [load, reload])

  function togglePanel(key: string) {
    setError('')
    setNotice('')
    setOpenKey((current) => current === key ? '' : key)
  }

  async function save(slug: string, body: WorkerTemplateWrite) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.saveWorkerTemplate(slug, body)
      setOpenKey('')
      await load()
      setNotice(`已保存模板「${body.name}」。`)
    } catch (cause) {
      const msg = errorText(cause)
      setError(msg)
      throw cause instanceof Error ? cause : new Error(msg)
    } finally {
      setBusy(false)
    }
  }

  async function toggleEnabled(tpl: WorkerTemplateDto) {
    if (busy || restricted) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.patchWorkerTemplate(tpl.slug, { enabled: !tpl.enabled })
      await load()
    } catch (cause) {
      setError(errorText(cause))
    } finally {
      setBusy(false)
    }
  }

  async function resetTemplate(tpl: WorkerTemplateDto) {
    if (busy || restricted) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.resetWorkerTemplate(tpl.slug)
      setOpenKey('')
      await load()
      setNotice(`已将内置模板「${tpl.name}」恢复默认。`)
    } catch (cause) {
      setError(errorText(cause))
    } finally {
      setBusy(false)
    }
  }

  async function deleteTemplate(tpl: WorkerTemplateDto) {
    if (busy || restricted) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.deleteWorkerTemplate(tpl.slug)
      setOpenKey('')
      await load()
      setNotice(`已删除模板「${tpl.name}」。`)
    } catch (cause) {
      setError(errorText(cause))
    } finally {
      setBusy(false)
    }
  }

  return (
    <PluginPage
      className="caps"
      title="Worker 模板"
      description="按岗位预设角色指令、技能白名单、权限档位与自动接力复核，派工时按需装配到在线执行机。"
      aria-label="Worker 模板"
      actions={!restricted && (
        <button type="button" className="p2p-btn p2p-btn--primary" disabled={busy} onClick={() => togglePanel('new')}>
          <Plus size={15} aria-hidden="true" />新建模板
        </button>
      )}
    >
      {restricted && <PageNotice tone="neutral">云端工作区当前为只读模式，请在私人工作台管理 Worker 模板。</PageNotice>}
      {error && <PageNotice tone="danger">{error}</PageNotice>}
      {notice && <PageNotice tone="ok">{notice}</PageNotice>}
      {openKey === 'new' && !restricted && (
        <WorkerTemplateEditor
          templates={templates ?? []}
          capabilities={capabilities}
          disabled={busy}
          onCancel={() => setOpenKey('')}
          onSave={save}
        />
      )}
      {!templates ? (
        <PluginState
          variant={error ? 'error' : 'loading'}
          title={error ? '读取 Worker 模板失败' : '正在读取 Worker 模板…'}
          action={error ? <button type="button" className="p2p-btn" onClick={() => setReload((n) => n + 1)}>重试</button> : undefined}
        />
      ) : templates.length === 0 ? (
        <PluginState variant="empty" title="暂无 Worker 模板" description="点击「新建模板」创建一个角色预设。" />
      ) : (
        <section className="cap-section" aria-label="已配置模板">
        <div className="cap-list">
          {templates.map((tpl) => {
            const expanded = openKey === tpl.slug
            const confirmDelete = openKey === `delete:${tpl.slug}`
            const Arrow = expanded ? ChevronDown : ChevronRight
            const tags = [
              tpl.builtin ? (tpl.customized ? '内置 · 已自定义' : '内置') : '自定义',
              TIER_LABELS[tpl.access_tier] ?? tpl.access_tier,
              tpl.executor || '自动路由',
              tpl.equipment.length ? `${tpl.equipment.length} 项能力` : '无预设能力',
              tpl.inherit_global_auto_attach ? '继承全局技能' : '仅白名单能力',
              tpl.handoff ? `自动复核 → ${tpl.handoff.review_template}` : null,
            ].filter(Boolean).join(' · ')
            return (
              <article key={tpl.slug} data-worker-template={tpl.slug}>
                <div className="cap-row">
                  <span className="cap-icon"><Bot size={16} aria-hidden="true" /></span>
                  <div className="cap-meta">
                    <div className="cap-meta__head">
                      <strong>{tpl.name}</strong>
                      <code>{tpl.slug}</code>
                    </div>
                    {tpl.summary && <p title={tpl.summary}>{tpl.summary}</p>}
                    <div className="cap-meta__meta">
                      <StatusDot tone={tpl.enabled ? (tpl.readiness.ready ? 'ok' : 'wait') : 'neutral'}>
                        {!tpl.enabled ? '已停用' : tpl.readiness.ready ? '已就绪' : '需补齐'}
                      </StatusDot>
                      <span>{tags}</span>
                    </div>
                    {tpl.enabled && !tpl.readiness.ready && tpl.readiness.issues.length > 0 && (
                      <p className="cap-form__note" role="status">{tpl.readiness.issues.join('；')}</p>
                    )}
                  </div>
                  <div className="cap-toggles">
                    <span className="cap-toggle">
                      <span className="cap-toggle__label">启用</span>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={tpl.enabled}
                        aria-label={`${tpl.name} 启用`}
                        className="cap-switch"
                        disabled={busy || restricted || expanded}
                        onClick={() => void toggleEnabled(tpl)}
                      />
                    </span>
                  </div>
                  <div className="cap-actions">
                    {tpl.builtin && tpl.customized && !restricted && (
                      <button
                        type="button"
                        className="p2p-btn p2p-btn--ghost"
                        disabled={busy}
                        aria-label={`恢复默认 ${tpl.name}`}
                        onClick={() => void resetTemplate(tpl)}
                      >
                        <RotateCcw size={14} aria-hidden="true" />恢复默认
                      </button>
                    )}
                    <button
                      type="button"
                      className="p2p-btn p2p-btn--ghost p2p-btn--icon cap-icon-btn"
                      aria-label={`编辑 ${tpl.name}`}
                      aria-expanded={expanded}
                      disabled={busy || restricted}
                      onClick={() => togglePanel(tpl.slug)}
                    >
                      <Arrow size={16} aria-hidden="true" />
                    </button>
                    {!tpl.builtin && !restricted && (
                      <button
                        type="button"
                        className="p2p-btn p2p-btn--ghost p2p-btn--icon cap-icon-btn"
                        aria-label={`删除 ${tpl.name}`}
                        disabled={busy}
                        onClick={() => togglePanel(`delete:${tpl.slug}`)}
                      >
                        <Trash2 size={16} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>
                {expanded && !restricted && (
                  <WorkerTemplateEditor
                    key={`${tpl.slug}:${tpl.updated_at ?? 'factory'}`}
                    initial={tpl}
                    templates={templates}
                    capabilities={capabilities}
                    disabled={busy}
                    onCancel={() => setOpenKey('')}
                    onSave={save}
                  />
                )}
                {confirmDelete && !restricted && (
                  <div className="cap-confirm" role="group" aria-label={`确认删除 ${tpl.name}`}>
                    <p>删除自定义模板「{tpl.name}」？</p>
                    <div className="cap-confirm__actions">
                      <button type="button" className="p2p-btn" onClick={() => setOpenKey('')}>取消</button>
                      <button type="button" className="p2p-btn p2p-btn--danger" disabled={busy} onClick={() => void deleteTemplate(tpl)}>确认删除</button>
                    </div>
                  </div>
                )}
              </article>
            )
          })}
        </div>
        </section>
      )}
    </PluginPage>
  )
}
