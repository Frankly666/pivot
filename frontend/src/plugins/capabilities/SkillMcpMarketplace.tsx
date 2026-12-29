import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronDown, Ellipsis, Link2, MessageSquare, Plus, RefreshCw, Search, Server, Upload, X } from 'lucide-react'
import type { MarketplaceItem, MarketplaceSnapshot, MarketplaceUpdatePolicy } from '../../contracts/marketplace'
import { KernelTransport } from '../../lib/transport'
import { pushStatusToast } from '../../ui/CraftToast'
import { PageNotice, PluginState, StatusDot } from '../shared/PluginPage'
import ToolboxDialog from './ToolboxDialog'
import { MarketplaceCard } from './MarketplaceCard'
import { MarketplaceReviewDialog, MarketplaceSourcesDialog, MarketplaceUrlInstallDialog } from './MarketplaceModals'
import './marketplace.css'

type InstallFilter = 'all' | 'installed' | 'available'
type KindFilter = 'all' | 'skill' | 'mcp' | 'plugin'

export function SkillMcpMarketplace({
  api,
  onOpenDailyConfig,
}: {
  readonly api: KernelTransport
  readonly onOpenDailyConfig?: (seed?: string) => void
}) {
  const [snapshot, setSnapshot] = useState<MarketplaceSnapshot | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [installFilter, setInstallFilter] = useState<InstallFilter>('all')
  const [kindFilter, setKindFilter] = useState<KindFilter>('all')
  const [category, setCategory] = useState('all')
  const [query, setQuery] = useState('')
  const [reviewItem, setReviewItem] = useState<MarketplaceItem | null>(null)
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const [urlOpen, setUrlOpen] = useState(false)
  const [toolboxOpen, setToolboxOpen] = useState(false)
  const [addMenuOpen, setAddMenuOpen] = useState(false)
  const addRef = useRef<HTMLDivElement>(null)

  const load = useCallback(async (force = false) => {
    setLoading(true)
    setError('')
    try {
      const next = await api.fetchMarketplace(force)
      setSnapshot(next)
      setReviewItem(prev => prev ? (next.items.find(i => i.id === prev.id) ?? null) : null)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '读取能力商城失败')
    } finally {
      setLoading(false)
    }
  }, [api])

  useEffect(() => { void load(false) }, [load])

  useEffect(() => {
    if (!addMenuOpen) return
    const onDoc = (event: MouseEvent) => {
      if (addRef.current && !addRef.current.contains(event.target as Node)) setAddMenuOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setAddMenuOpen(false) }
    window.addEventListener('mousedown', onDoc)
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('mousedown', onDoc); window.removeEventListener('keydown', onKey) }
  }, [addMenuOpen])

  const installItem = async (item: MarketplaceItem) => {
    setBusy(true)
    try {
      await api.installMarketplaceItem({ item_id: item.id, auto_enable: true })
      pushStatusToast(`已安装「${item.name}」，对话与 Worker 可立即使用`, 'ok', 2800)
      setReviewItem(null)
      await load(false)
    } catch (cause) {
      pushStatusToast(cause instanceof Error ? cause.message : '安装失败', 'danger', 3400)
    } finally {
      setBusy(false)
    }
  }

  const toggleEnabled = async (item: MarketplaceItem) => {
    if (item.kind === 'plugin') return
    setBusy(true)
    try {
      await api.writeCapability(item.kind, item.slug, { method: 'PATCH', body: { enabled: !item.enabled } })
      pushStatusToast(`${item.enabled ? '已停用' : '已启用'}「${item.name}」`, 'ok', 2200)
      await load(false)
    } catch (cause) {
      pushStatusToast(cause instanceof Error ? cause.message : '操作失败', 'danger', 3200)
    } finally {
      setBusy(false)
    }
  }

  const uninstallItem = async (item: MarketplaceItem) => {
    setBusy(true)
    try {
      if (item.kind === 'plugin') await api.removeMarketplacePlugin(item.slug)
      else await api.writeCapability(item.kind, item.slug, { method: 'DELETE' })
      pushStatusToast(`已卸载「${item.name}」`, 'neutral', 2400)
      setReviewItem(null)
      await load(false)
    } catch (cause) {
      pushStatusToast(cause instanceof Error ? cause.message : '卸载失败', 'danger', 3200)
    } finally {
      setBusy(false)
    }
  }

  const changePolicy = async (policy: MarketplaceUpdatePolicy) => {
    setBusy(true)
    try {
      await api.setMarketplacePolicy(policy)
      pushStatusToast(policy === 'auto' ? '已开启安全自动更新' : '已切换为仅手动更新', 'ok', 2200)
      await load(false)
    } catch (cause) {
      pushStatusToast(cause instanceof Error ? cause.message : '策略更新失败', 'danger', 3000)
    } finally {
      setBusy(false)
    }
  }

  const needle = query.trim().toLowerCase()
  const filtered = useMemo(() => {
    if (!snapshot) return []
    return snapshot.items.filter(item => {
      if (installFilter === 'installed' && !item.installed) return false
      if (installFilter === 'available' && item.installed) return false
      if (kindFilter !== 'all' && item.kind !== kindFilter) return false
      if (category !== 'all' && item.category !== category) return false
      if (needle && !`${item.name} ${item.slug} ${item.summary} ${item.publisher} ${item.catalog_name}`.toLowerCase().includes(needle)) return false
      return true
    })
  }, [snapshot, installFilter, kindFilter, category, needle])

  const showFeatured = installFilter === 'all' && kindFilter === 'all' && category === 'all' && !needle
  const featured = useMemo(() => filtered.filter(i => i.featured), [filtered])
  const rest = useMemo(() => showFeatured ? filtered.filter(i => !i.featured) : filtered, [filtered, showFeatured])
  const catLabelMap = useMemo(() => Object.fromEntries((snapshot?.categories ?? []).map(c => [c.id, c.label])), [snapshot])

  const renderCard = (item: MarketplaceItem) => (
    <MarketplaceCard
      key={item.id}
      item={item}
      categoryLabel={catLabelMap[item.category] ?? item.category}
      busy={busy}
      onInspect={setReviewItem}
      onInstall={next => void installItem(next)}
    />
  )

  return (
    <div className="mp-root" data-marketplace="">
      <div className="mp-top">
        <div className="mp-top__title">
          <strong>能力与插件商城</strong>
          <span className="mp-top__pill">多源联邦目录</span>
          <small>一次安装，对话、看板与全部 Agent 立即共用</small>
        </div>
        <div className="mp-top__actions">
          <div className="mp-add-wrap" ref={addRef}>
            <button type="button" className="p2p-btn mp-add-btn" aria-expanded={addMenuOpen} onClick={() => setAddMenuOpen(v => !v)}>
              <Plus size={15} aria-hidden />
              <span>添加能力</span>
              <ChevronDown size={13} aria-hidden />
            </button>
            {addMenuOpen && (
              <div className="mp-menu" role="menu">
                <button type="button" role="menuitem" onClick={() => { setAddMenuOpen(false); setUrlOpen(true) }}>
                  <Link2 size={14} aria-hidden /><span>从 URL / Git 链接安装</span>
                </button>
                <button type="button" role="menuitem" onClick={() => { setAddMenuOpen(false); setToolboxOpen(true) }}>
                  <Upload size={14} aria-hidden /><span>导入 SKILL.md / MCP JSON</span>
                </button>
                {onOpenDailyConfig && (
                  <button type="button" role="menuitem" onClick={() => {
                    setAddMenuOpen(false)
                    onOpenDailyConfig('帮我推荐并安装适合我当前工作区的 Skill、MCP 或插件，也可以直接帮我写一个新的 Skill。')
                  }}>
                    <MessageSquare size={14} aria-hidden /><span>在对话中让 AI 生成并安装</span>
                  </button>
                )}
              </div>
            )}
          </div>
          <button type="button" className="mp-icon-btn" aria-label="管理目录源" title="管理目录源与更新策略" onClick={() => setSourcesOpen(true)}>
            <Ellipsis size={16} aria-hidden />
          </button>
        </div>
      </div>

      <div className="mp-toolbar">
        <div className="mp-seg" role="group" aria-label="安装状态筛选">
          <button type="button" className={installFilter === 'all' ? 'is-active' : undefined} onClick={() => setInstallFilter('all')}>全部</button>
          <button type="button" className={installFilter === 'installed' ? 'is-active' : undefined} onClick={() => setInstallFilter('installed')}>
            已安装 <b>{snapshot?.installed_count ?? 0}</b>
          </button>
          <button type="button" className={installFilter === 'available' ? 'is-active' : undefined} onClick={() => setInstallFilter('available')}>未安装</button>
        </div>
        <label className="mp-search">
          <Search size={14} aria-hidden />
          <input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="搜索 Skill、MCP、作者或用途…" aria-label="搜索能力商城" />
          {query && (
            <button type="button" className="mp-search__clear" aria-label="清空搜索" onClick={() => setQuery('')}>
              <X size={13} aria-hidden />
            </button>
          )}
        </label>
        <div className="mp-seg mp-seg--compact" role="group" aria-label="类型筛选">
          {([['all', '全部'], ['skill', 'Skill'], ['mcp', 'MCP'], ['plugin', '插件']] as const).map(([k, lbl]) => (
            <button key={k} type="button" className={kindFilter === k ? 'is-active' : undefined} onClick={() => setKindFilter(k)}>{lbl}</button>
          ))}
        </div>
        <button type="button" className="mp-icon-btn" aria-label="刷新目录" title="刷新全部目录源" disabled={loading} onClick={() => void load(true)}>
          <RefreshCw size={15} className={loading ? 'mp-spin' : undefined} aria-hidden />
        </button>
      </div>

      <div className="mp-cats" role="group" aria-label="分类筛选">
        <button type="button" className={`mp-cat-pill${category === 'all' ? ' is-active' : ''}`} onClick={() => setCategory('all')}>全部分类</button>
        {(snapshot?.categories ?? []).map(cat => (
          <button key={cat.id} type="button" className={`mp-cat-pill${category === cat.id ? ' is-active' : ''}`} onClick={() => setCategory(cat.id)}>
            {cat.label}
          </button>
        ))}
      </div>

      {error && <PageNotice tone="danger" role="alert">{error}</PageNotice>}
      {loading && !snapshot && <PluginState variant="loading" compact title="正在聚合能力商城目录…" />}

      {snapshot && (
        <>
          {showFeatured && featured.length > 0 && (
            <section className="mp-section" aria-label="精选推荐">
              <div className="mp-section__head">
                <h2>精选 · 开箱即用</h2>
                <span>官方核验或主流 MCP 模板，支持对话与全部 Worker 共用</span>
              </div>
              <div className="mp-grid">{featured.map(renderCard)}</div>
            </section>
          )}

          {installFilter === 'installed' && snapshot.custom_installed.length > 0 && (
            <section className="mp-section" aria-label="自定义已安装能力">
              <div className="mp-section__head"><h2>自定义安装 ({snapshot.custom_installed.length})</h2></div>
              <div className="mp-custom-list">
                {snapshot.custom_installed.map(rec => (
                  <div key={`${rec.kind}:${rec.slug}`} className="mp-custom-row">
                    <span className="mp-source-row__icon"><Server size={14} aria-hidden /></span>
                    <div className="mp-source-row__info">
                      <strong>{rec.name} <code>{rec.slug}</code></strong>
                      <span>{rec.summary || rec.kind}</span>
                    </div>
                    <StatusDot tone={rec.enabled ? 'ok' : 'neutral'}>{rec.enabled ? '已启用' : '已停用'}</StatusDot>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="mp-section" aria-label={showFeatured ? '更多能力' : '筛选结果'}>
            <div className="mp-section__head">
              <h2>{showFeatured ? '更多能力 · 来自你的所有目录' : `匹配结果 · ${filtered.length} 项`}</h2>
            </div>
            {rest.length > 0 ? (
              <div className="mp-grid">{rest.map(renderCard)}</div>
            ) : !showFeatured && (
              <PluginState variant="empty" compact title="未找到匹配的能力" description="换个关键词、切换筛选，或点击右上角「添加能力」。" />
            )}
          </section>
        </>
      )}

      <MarketplaceReviewDialog
        item={reviewItem}
        busy={busy}
        onClose={() => setReviewItem(null)}
        onInstall={item => void installItem(item)}
        onToggleEnabled={item => void toggleEnabled(item)}
        onUninstall={item => void uninstallItem(item)}
      />
      <MarketplaceSourcesDialog
        open={sourcesOpen}
        sources={snapshot?.sources ?? []}
        policy={snapshot?.update_policy ?? 'auto'}
        busy={busy}
        onClose={() => setSourcesOpen(false)}
        onAddSource={async req => {
          setBusy(true)
          try {
            await api.addMarketplaceSource(req)
            pushStatusToast('已订阅新目录源', 'ok', 2200)
            await load(true)
          } finally { setBusy(false) }
        }}
        onRemoveSource={sourceId => void (async () => {
          setBusy(true)
          try {
            await api.removeMarketplaceSource(sourceId)
            pushStatusToast('已移除目录源', 'neutral', 2000)
            await load(false)
          } finally { setBusy(false) }
        })()}
        onPolicyChange={policy => void changePolicy(policy)}
      />
      <MarketplaceUrlInstallDialog
        open={urlOpen}
        busy={busy}
        onClose={() => setUrlOpen(false)}
        onSubmit={async url => {
          setBusy(true)
          try {
            const res = await api.installMarketplaceItem({ url, auto_enable: true })
            pushStatusToast(`已安装「${res.capability.name}」`, 'ok', 2800)
            await load(false)
          } finally { setBusy(false) }
        }}
      />
      {toolboxOpen && <ToolboxDialog api={api} start="import" onClose={() => setToolboxOpen(false)} onPublished={() => void load(false)} />}
    </div>
  )
}
