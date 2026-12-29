import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ChevronRight } from 'lucide-react'
import type { PluginCatalogDto } from '../../contracts/api'
import { registeredCatalog } from '../../contracts/workflow'
import { accessLabel } from '../../lib/labels'
import type { KernelTransport } from '../../lib/transport'
import { useCatalog } from '../capabilities/useCatalog'
import { MarketplaceCover } from '../capabilities/MarketplaceCover'
import type { InstalledProps } from '../capabilities/InstalledCapabilities'
import { HostExtensionsPanel } from './HostExtensionsPanel'

interface PluginsTabProps extends InstalledProps {
  plugins: readonly PluginCatalogDto[]
  resolveDetail?: (runtime: readonly PluginCatalogDto[]) => string | undefined
  drafts: ReactNode
}

async function readRegistered(api: KernelTransport, signal: AbortSignal) {
  return registeredCatalog.parse(await api.registeredPlugins(signal))
}

function removable(plugin: PluginCatalogDto, snapshot?: InstalledProps['snapshot']) {
  const slug = plugin.slug || plugin.name
  const source = plugin.source
  const listings = snapshot?.items.filter(item => item.kind === 'plugin' && item.slug === slug) ?? []
  if (source === 'builtin' || listings.some(item => item.builtin_plugin === true)) return false
  return source === 'user' || listings.some(item => item.installed && item.builtin_plugin === false) ||
    Boolean(snapshot?.custom_installed.some(item => item.kind === 'plugin' && item.slug === slug && item.source === 'user'))
}

function matchesQuery(plugin: PluginCatalogDto, needle: string) {
  return [plugin.slug || plugin.name, plugin.name, plugin.summary, plugin.when_to_use, plugin.executor]
    .some(field => field.toLowerCase().includes(needle))
}

export function PluginsTabPanel({ api, snapshot, plugins, resolveDetail, drafts, query, revision,
  onChanged, onPublish, onOpenDailyConfig, empty }: PluginsTabProps) {
  const catalog = useCatalog(api, revision, readRegistered)
  const runtime = catalog.failure && plugins.length ? plugins : catalog.data ?? plugins
  const needle = query.trim().toLowerCase()
  const filtered = runtime.filter(plugin => matchesQuery(plugin, needle))
  const [hostOpen, setHostOpen] = useState(false)
  const [draftsOpen, setDraftsOpen] = useState(false)
  const [removing, setRemoving] = useState<string>()
  const [removeError, setRemoveError] = useState('')
  const requested = useRef<HTMLDetailsElement>(null)
  const focused = useRef<string | undefined>(undefined)
  const target = resolveDetail?.(runtime)
  const showTarget = filtered.some(plugin => plugin.name === target)
  useEffect(() => {
    if (!resolveDetail) focused.current = undefined
    const details = requested.current
    if (!catalog.pending && !catalog.failure && target && showTarget && details && focused.current !== target) {
      details.open = true
      details.querySelector('summary')?.focus()
      focused.current = target
    }
  }, [resolveDetail, target, showTarget, catalog.pending, catalog.failure])

  async function uninstall(slug: string) {
    if (removing) return
    setRemoving(slug)
    setRemoveError('')
    try {
      const result = await api.removeMarketplacePlugin(slug)
      if (!result.deleted) setRemoveError(`未找到可卸载的插件 ${slug}，正在重新读取目录。`)
      onChanged()
    } catch (cause) {
      setRemoveError(cause instanceof Error ? cause.message : '卸载失败，请重试。')
    } finally {
      setRemoving(undefined)
    }
  }

  return <div className="mp-stack">
    {catalog.pending && !runtime.length && <p role="status">正在读取插件目录…</p>}
    {catalog.failure && <p role="alert" className="mp-error">{runtime.length
      ? '无法更新任务插件，当前显示最近一次工作区快照。' : '无法读取插件目录。'} <button type="button"
      className="p2p-btn" onClick={onChanged}>重新读取</button></p>}
    {resolveDetail && !catalog.pending && !catalog.failure && !target &&
      <p role="status">该插件当前不可用，已返回已注册目录。</p>}
    {removeError && <p className="mp-error" role="alert">{removeError}</p>}
    {!runtime.length && !catalog.pending && !catalog.failure && empty}
    {!!runtime.length && !filtered.length && <p role="status">没有匹配的已安装插件，请调整搜索词。</p>}
    {!!filtered.length && <div className="mp-grid" aria-busy={catalog.pending}>
      {filtered.map(plugin => {
        const slug = plugin.slug || plugin.name
        const canRemove = removable(plugin, snapshot)
        return <article className="mp-card" key={slug} data-kubai-trigger="">
          <MarketplaceCover item={{ kind: 'plugin', name: plugin.name, slug, badge: plugin.executor || '插件' }} />
          <div className="mp-card__body">
            <div className="mp-card__head">
              <strong className="mp-card__title">{plugin.name}</strong>
              <span className="mp-tag">{accessLabel(plugin.access) || '权限未声明'}</span>
            </div>
            <div className="mp-card__sub">{[plugin.version, plugin.executor].filter(Boolean).join(' · ')}</div>
            {plugin.summary && <p className="mp-card__desc mp-card__desc--clamp">{plugin.summary}</p>}
            <details className="mp-disclosure" ref={target === plugin.name ? requested : undefined} data-workflow={plugin.name}>
              <summary><ChevronRight size={13} className="mp-disclosure__chev" aria-hidden /><span>查看插件规格</span></summary>
              <dl className="mp-spec-dl">
                <dt>适用场景</dt><dd>{plugin.when_to_use || '未指定'}</dd>
                <dt>节点要求</dt><dd>{plugin.requires.join('、') || '无额外要求'}</dd>
                <dt>产物</dt><dd>{plugin.outputs.join('、') || '未声明'}</dd>
                <dt>展示</dt><dd>{plugin.renderer || '未指定'}</dd>
              </dl>
            </details>
          </div>
          {(onOpenDailyConfig || onPublish || canRemove) && <footer className="mp-card__foot">
            <div className="mp-foot-links">
              {onPublish && <button type="button" className="mp-ghost-btn"
                onClick={() => onPublish({ kind: 'plugin', slug, name: plugin.name, summary: plugin.summary, origin: 'installed' })}>上架到商城</button>}
              {canRemove && <button type="button" className="mp-ghost-btn mp-ghost-btn--danger"
                disabled={!!removing || catalog.pending || !!catalog.failure} onClick={() => void uninstall(slug)}>
                {removing === slug ? '正在卸载…' : '卸载'}</button>}
            </div>
            {onOpenDailyConfig && <button type="button" className="p2p-btn p2p-btn--primary mp-cta"
              onClick={() => onOpenDailyConfig(`请使用任务插件 ${slug} 发起任务，先与我确认任务目标。`)}>用此插件发起任务</button>}
          </footer>}
        </article>
      })}
    </div>}
    <details className="mp-section-box mp-disclosure-panel" onToggle={event => setHostOpen(event.currentTarget.open)}>
      <summary><ChevronRight size={14} className="mp-disclosure__chev" aria-hidden /><span>微内核扩展</span></summary>
      {hostOpen && <HostExtensionsPanel api={api} />}
    </details>
    <details className="mp-section-box mp-disclosure-panel" onToggle={event => setDraftsOpen(event.currentTarget.open)}>
      <summary><ChevronRight size={14} className="mp-disclosure__chev" aria-hidden /><span>已导入工作流草稿</span></summary>
      {draftsOpen && drafts}
    </details>
  </div>
}
