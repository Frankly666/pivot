import { useState, type ReactNode } from 'react'
import type { MarketplaceItem, MarketplaceKind, MarketplaceSnapshot } from '../../contracts/marketplace'
import type { KernelTransport } from '../../lib/transport'
import { pushStatusToast } from '../../ui/CraftToast'
import { PageNotice, PluginState } from '../shared/PluginPage'
import { SourcesTabPanel } from '../library/SourcesTabPanel'
import { MarketplaceCard } from './MarketplaceCard'
import { MarketplaceReviewDialog } from './MarketplaceModals'
import { PublishExistingModal } from './CapabilityUploadPublishModal'
import { errorText, useMarketplace } from './useCatalog'
import './marketplace.css'

export function MarketplaceGrid({ api, snapshot, kind, query, onChanged, onPublish, empty }: {
  api: KernelTransport
  snapshot: MarketplaceSnapshot
  kind?: MarketplaceKind
  query: string
  onChanged: () => void
  onPublish?: (item: MarketplaceItem) => void
  empty: ReactNode
}) {
  const [reviewId, setReviewId] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const needle = query.trim().toLowerCase()
  const items = snapshot.items.filter(item => (!kind || item.kind === kind) &&
    [item.name, item.slug, item.summary, item.publisher, item.catalog_name].some(s => s.toLowerCase().includes(needle)))
  const review = items.find(item => item.id === reviewId)
  const canUnpublish = review && snapshot.sources.some(src => src.id === review.catalog_id && src.can_publish)
  const labels = new Map(snapshot.categories.map(category => [category.id, category.label]))

  function inspect(item?: MarketplaceItem) {
    setError('')
    setReviewId(item?.id)
  }
  async function change(request: () => Promise<unknown>) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await request()
      inspect()
      onChanged()
    } catch (cause) { setError(errorText(cause, '操作失败，请重试。')) }
    finally { setBusy(false) }
  }
  const install = (item: MarketplaceItem) => change(async () => {
    await api.installMarketplaceItem({ item_id: item.id, auto_enable: true })
    pushStatusToast((item.installed ? '已更新' : '已安装') + '「' + item.name + '」')
  })
  return <div className="mp-stack" data-marketplace="">
    {error && !review && <PageNotice role="alert" tone="danger">{error}</PageNotice>}
    {items.length ? <div className="mp-grid">
      {items.map(item => <MarketplaceCard key={item.id} item={item} busy={busy} onInspect={inspect} onInstall={install}
        categoryLabel={labels.get(item.category) ?? item.category} />)}
    </div> : needle ? <PluginState variant="empty" compact title="没有匹配的商城条目" description="试试其他名称、用途或发布者。" /> : empty}
    <MarketplaceReviewDialog item={review ?? null} busy={busy} onClose={() => inspect()} error={error} onInstall={install}
      onToggleEnabled={({ kind, slug, enabled }) => {
        if (kind !== 'plugin') void change(() => api.writeCapability(kind, slug, { method: 'PATCH', body: { enabled: !enabled } }))
      }}
      onUninstall={({ kind, slug }) => change(async () => {
        if (kind !== 'plugin') return api.writeCapability(kind, slug, { method: 'DELETE' })
        const result = await api.removeMarketplacePlugin(slug)
        if (!result.deleted) throw new Error('未找到可卸载的插件，请刷新目录。')
      })}
      onPublish={onPublish && (item => { inspect(); onPublish(item) })}
      onUnpublish={canUnpublish ? item => change(async () => {
        const result = await api.unpublishFromMarketplace(item.catalog_id, item.kind, item.slug)
        if (!result.ok) throw new Error('下架失败，请重试。')
        pushStatusToast(result.deleted ? '已从商城下架' : '该条目已不在商城中')
      }) : undefined} />
  </div>
}

/** Standalone catalog for hosts without the library's tab controls. */
export function SkillMcpMarketplace({ api, onOpenDailyConfig }: {
  api: KernelTransport; onOpenDailyConfig?: (seed?: string) => void
}) {
  const { snapshot, pending, failure, refresh } = useMarketplace(api)
  const [sources, setSources] = useState(false)
  const [publish, setPublish] = useState<MarketplaceItem>()
  const publishable = snapshot?.sources.filter(src => src.can_publish) ?? []
  return <div className="mp-stack">
    <div className="mp-actions">
      <button type="button" className="p2p-btn" onClick={() => setSources(!sources)}>{sources ? '返回商城' : '管理商城源'}</button>
      <button type="button" className="p2p-btn" disabled={pending} onClick={refresh}>刷新目录</button>
      {onOpenDailyConfig && <button type="button" className="p2p-btn"
        onClick={() => onOpenDailyConfig('请帮我查找并安装适合当前工作区的插件、MCP 或 Skill。')}>在对话中安装</button>}
    </div>
    {failure && <PageNotice tone="danger" role="alert">{errorText(failure.cause, '读取商城目录失败。')}</PageNotice>}
    {pending && !snapshot && <PluginState variant="loading" title="正在读取商城目录…" compact />}
    {snapshot && (sources ? <SourcesTabPanel api={api} snapshot={snapshot} onChanged={refresh} /> :
      <MarketplaceGrid api={api} snapshot={snapshot} query="" onChanged={refresh} onPublish={publishable.length ? setPublish : undefined}
        empty={<PluginState variant="empty" compact title="暂无商城条目" action={<button type="button" className="p2p-btn"
          onClick={() => setSources(true)}>订阅商城源</button>} />} />)}
    {publish && <PublishExistingModal item={publish} api={api} sources={publishable} onChanged={refresh} onClose={() => setPublish(undefined)} />}
  </div>
}
