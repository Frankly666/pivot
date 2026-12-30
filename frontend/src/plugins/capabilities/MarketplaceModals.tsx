import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { AlertTriangle, CheckCircle2, ExternalLink, X } from 'lucide-react'
import type { MarketplaceItem, MarketplaceSource, MarketplaceUpdatePolicy } from '../../contracts/marketplace'
import type { KernelTransport } from '../../lib/transport'
import { SourceForm, UpdatePolicy } from '../library/SourcesTabPanel'
import { tiers } from './definitions'
import { listingMeta } from './MarketplaceCard'
import { resolveCoverSrc } from './MarketplaceCover'
import { errorText } from './useCatalog'
import { CraftFoilCard } from '../../ui/CraftFoilCard'
import { pushProgressToast, updateProgressToast } from '../../ui/CraftToast'

export function MarketplaceDialog({ title, busy, onClose, children, review, sources }: {
  title: string; busy?: boolean; onClose: () => void; children: ReactNode; review?: boolean; sources?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const node = dialog.current
    node?.showModal?.()
    return () => node?.close?.()
  }, [])
  const node = <dialog ref={dialog} className="mp-dialog" role="dialog" aria-modal="true" aria-label={title}
    data-mp-review={review ? '' : undefined} data-mp-sources={sources ? '' : undefined}
    onCancel={e => { e.preventDefault(); if (!busy) onClose() }}
    onClick={e => {
      if (busy || e.target !== e.currentTarget) return
      const box = e.currentTarget.getBoundingClientRect()
      if (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom) onClose()
    }}>
    <header className="mp-dialog__head">
      <strong>{title}</strong>
      <button type="button" className="mp-icon-btn" aria-label="关闭" disabled={busy} onClick={onClose}><X size={16} aria-hidden /></button>
    </header>
    {children}
  </dialog>
  return typeof document !== 'undefined' && document.body && import.meta.env.MODE !== 'test'
    ? createPortal(node, document.body) : node
}

type ItemAction = (item: MarketplaceItem) => void | Promise<void>
export function MarketplaceReviewDialog({ item, busy, error, onClose, onInstall, onToggleEnabled,
  onUninstall, onPublish, onUnpublish }: {
  item: MarketplaceItem | null
  busy: boolean
  error?: string
  onClose: () => void
  onInstall: ItemAction
  onToggleEnabled: ItemAction
  onUninstall: ItemAction
  onPublish?: ItemAction
  onUnpublish?: ItemAction
}) {
  if (!item) return null
  const selected = item
  const label = item.update_available ? (item.update_hold_reason ? '审核并更新' : '更新到 v' + item.version)
    : item.review_required ? '审核并安装' : '安装并启用'
  const builtin = item.kind === 'plugin' && item.builtin_plugin
  async function installWithProgress() {
    const toastId = pushProgressToast(`${label}「${selected.name}」`, 16, { delayMs: 500, stageText: '正在校验定义与权限' })
    try {
      await onInstall(selected)
      updateProgressToast(toastId, { text: `${selected.name} 已完成`, done: true, tone: 'ok' })
    } catch (cause) {
      updateProgressToast(toastId, { text: cause instanceof Error ? cause.message : '操作失败，请重试。', done: true, tone: 'danger' })
    }
  }
  return <MarketplaceDialog title={item.name} onClose={onClose} busy={busy} review>
    <div className="mp-dialog__body">
      <CraftFoilCard name={item.name} badge={item.kind.toUpperCase()} coverSrc={resolveCoverSrc(item)}
        hash={item.sha256} publisher={item.publisher} version={item.version} sourceUrl={item.source_url}
        accessTier={tiers[item.access_tier]} />
      <div className="mp-card__sub">
        {listingMeta(item)}
        {/^https:\/\//i.test(item.source_url) && <a href={item.source_url} target="_blank" rel="noreferrer">
          来源 <ExternalLink size={11} aria-hidden /></a>}
      </div>
      {item.summary && <p className="mp-card__desc">{item.summary}</p>}
      <div className="mp-actions">
        {[...new Set([tiers[item.access_tier], ...item.permissions])].map(perm => <span key={perm} className="mp-tag">{perm}</span>)}
      </div>
      {item.update_hold_reason && <p role="status" className="mp-warning">
        {item.update_hold_reason === 'access' ? '新版本申请了更高权限' : '新版本来源仓库已变化'}，已暂停自动更新，请核对定义。
      </p>}
      {!!item.env_keys.length && <section className="mp-section-box">
        <h3>所需环境变量</h3>
        {item.env_keys.map(key => <div key={key} className="mp-actions">
          {item.env_status[key] ? <CheckCircle2 size={14} aria-hidden /> : <AlertTriangle size={14} aria-hidden />}
          <code>{key}</code>{item.env_status[key] ? '本机已就绪' : '需在本机配置后调用'}
        </div>)}
      </section>}
      <section className="mp-section-box">
        <h3>{item.kind === 'skill' ? 'SKILL.md 定义预览' : item.kind === 'plugin' ? 'plugin.yaml 工作流定义预览' : 'MCP 配置定义预览'}</h3>
        <pre className="mp-code">{item.preview}</pre>
      </section>
      {error && <p role="alert" className="mp-error">{error}</p>}
    </div>
    <footer className="mp-dialog__foot">
      {onUnpublish && <button type="button" className="p2p-btn mp-danger-btn" disabled={busy} onClick={() => onUnpublish(item)}>从商城下架</button>}
      {item.installed && <>
        {builtin ? <span className="mp-card__sub">内置插件受保护</span> :
          <button type="button" className="p2p-btn mp-danger-btn" disabled={busy} onClick={() => onUninstall(item)}>卸载</button>}
        {item.kind !== 'plugin' && <button type="button" className="p2p-btn" disabled={busy}
          onClick={() => onToggleEnabled(item)}>{item.enabled ? '停用' : '启用'}</button>}
        {onPublish && <button type="button" className="p2p-btn" disabled={busy} onClick={() => onPublish(item)}>上架到商城</button>}
      </>}
      {(!item.installed || item.update_available) && <button type="button" disabled={busy}
        className="p2p-btn p2p-btn--primary" onClick={() => void installWithProgress()}>{label}</button>}
    </footer>
  </MarketplaceDialog>
}

export function MarketplaceSourcesDialog({ open, sources, policy, busy, onClose, onAddSource, onRemoveSource, onPolicyChange }: {
  open: boolean
  sources: readonly MarketplaceSource[]
  policy: MarketplaceUpdatePolicy
  busy: boolean
  onClose: () => void
  onAddSource: (req: Parameters<KernelTransport['addMarketplaceSource']>[0]) => Promise<void>
  onRemoveSource: (sourceId: string) => void
  onPolicyChange: (policy: MarketplaceUpdatePolicy) => void
}) {
  if (!open) return null
  return <MarketplaceDialog title="管理商城目录源" onClose={onClose} busy={busy} sources>
    <div className="mp-dialog__body">
      <UpdatePolicy policy={policy} busy={busy} onPolicyChange={onPolicyChange} />
      {sources.map(source => <div className="mp-actions" key={source.id}>
        <strong>{source.name}</strong><span>{source.location} · {source.count} 项</span>
        {source.kind !== 'builtin' && <button type="button" className="p2p-btn mp-danger-btn" disabled={busy}
          onClick={() => onRemoveSource(source.id)}>移除源</button>}
        {source.error && <span className="mp-error">{source.error}</span>}
      </div>)}
      <SourceForm busy={busy} onAddSource={onAddSource} />
    </div>
  </MarketplaceDialog>
}

export function MarketplaceUrlInstallDialog({ open, busy, onClose, onSubmit }: {
  open: boolean; busy: boolean; onClose: () => void; onSubmit: (url: string) => Promise<void>
}) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  async function submitWithProgress() {
    const toastId = pushProgressToast('正在从 URL 安装', 12, { delayMs: 500, stageText: '正在拉取并校验内容' })
    try {
      await onSubmit(url.trim())
      updateProgressToast(toastId, { text: '已从 URL 安装', done: true, tone: 'ok' })
      setUrl('')
      onClose()
    } catch (cause) {
      const message = errorText(cause, '安装失败')
      updateProgressToast(toastId, { text: message, done: true, tone: 'danger' })
      setError(message)
    }
  }
  if (!open) return null
  return <MarketplaceDialog title="从 HTTPS URL 安装" busy={busy} onClose={onClose}>
    <form className="mp-dialog__body" onSubmit={e => { e.preventDefault(); setError(''); void submitWithProgress() }}>
      <input className="mp-input" type="url" pattern="https://.+" aria-label="HTTPS URL" value={url}
        onChange={e => setUrl(e.target.value)} required />
      {error && <p className="mp-error" role="alert">{error}</p>}
      <button type="submit" className="p2p-btn p2p-btn--primary" disabled={busy || !url.trim()}>拉取并安装</button>
    </form>
  </MarketplaceDialog>
}
