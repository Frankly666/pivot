import { useMemo, useRef, useState } from 'react'
import { Loader2, RefreshCw } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import type { SettingsEntry } from '../../registry/plugins'
import { GroupedModelSelect } from './GroupedModelSelect'
import { composerModelView, selectedModel } from '../mission/composerModels'
import { friendlyModelLabel } from './ExecutorAgentIcon'

export const NAV_GROUPS = [{ id: 'personal', label: '个人' }, { id: 'workspace', label: '工作台' }] as const
export type SearchHit = { readonly id: string; readonly title: string; readonly group: string }

type RequestState =
  | { phase: 'refreshing' }
  | { phase: 'saving' | 'saved'; model: string }
  | { phase: 'failed'; model?: string; message: string }

function modelLabel(id: string) {
  const friendly = friendlyModelLabel(id)
  return friendly === '自定义模型' || friendly === id ? id : `${friendly} · ${id}`
}

export function MainBrainModelRow({ view, dispatch }: Pick<ScreenProps, 'view' | 'dispatch'>) {
  const model = selectedModel('main', view.settings, view.preferences)
  const catalog = composerModelView(view.settings)
  const modelIds = useMemo(() => [...new Set(catalog.models.map(({ id }) => id).filter(Boolean))], [catalog.models])
  const [request, setRequest] = useState<RequestState | null>(null)
  const inFlight = useRef(false)
  const busy = request?.phase === 'refreshing' || request?.phase === 'saving'
  const canSave = (id: string) => id !== model && modelIds.includes(id)

  async function update(id?: string) {
    if (inFlight.current || (id && !canSave(id))) return
    inFlight.current = true
    setRequest(id ? { phase: 'saving', model: id } : { phase: 'refreshing' })
    try {
      if (id) await dispatch.saveModel(id)
      else await dispatch.refreshModels()
      setRequest(id ? { phase: 'saved', model: id } : null)
    } catch (error) {
      setRequest({ phase: 'failed', model: id, message: error instanceof Error ? error.message : '请稍后重试。' })
    } finally { inFlight.current = false }
  }

  const retryModel = request?.phase === 'failed' && request.model && canSave(request.model) ? request.model : undefined
  const failed = request?.phase === 'failed'
  const notice = request?.phase === 'saving' ? '正在保存主脑模型…'
    : request?.phase === 'refreshing' ? '正在刷新模型目录…'
    : failed ? `${request.model ? '保存' : '刷新'}失败：${request.message}`
    : request?.phase === 'saved' && request.model === model ? '已保存，下一轮对话生效。'
    : catalog.state === 'unverified' && view.settings ? '模型目录尚未验证，请先刷新目录。'
    : catalog.notice ?? (model && !modelIds.includes(model) ? '已保存的模型不在当前目录中，请重新选择。' : '选择后自动保存，下一轮对话生效。')

  return (
    <section className="brain-card" data-settings-anchor="main-brain-model" data-mc="main-brain-model" data-busy={busy || undefined} aria-label="主脑对话" aria-busy={busy || undefined}>
      <div className="brain-card__heading">
        <div className="brain-card__title"><h2>主脑模型</h2><p>负责日常对话与任务分派。</p></div>
        <button type="button" aria-label="刷新模型目录" aria-disabled={busy} className="agent-header-btn" disabled={busy} onClick={() => void update()}>
          {request?.phase === 'refreshing' ? <Loader2 size={16} aria-hidden="true" className="animate-spin" /> : <RefreshCw size={16} aria-hidden="true" />}
          {request?.phase === 'refreshing' ? '刷新中…' : '刷新目录'}
        </button>
      </div>
      <div className="brain-card__control" data-settings-anchor="model">
        <GroupedModelSelect role="super-agent" ariaLabel="主脑模型" value={model} placeholder={model ? modelLabel(model) : '未选择模型'} disabled={!modelIds.length || busy} models={modelIds} onChange={(value) => void update(value)} />
        <div className="brain-card__feedback">
          <span className="p2-field-feedback" data-tone={failed ? 'danger' : request?.phase === 'saved' ? 'ok' : 'neutral'} role={failed ? 'alert' : 'status'}><i className="p2-status__dot" aria-hidden="true" />{notice}</span>
          {failed && <button type="button" onClick={() => void update(retryModel)} title={retryModel ? modelLabel(retryModel) : undefined}>{retryModel ? '重试保存' : '重试刷新'}</button>}
        </div>
      </div>
    </section>
  )
}

export function settingsGroups(ordered: readonly SettingsEntry[]) {
  return NAV_GROUPS.map((group) => ({ ...group, entries: ordered.filter(p => p.group === group.id) })).filter(g => g.entries.length > 0)
}
