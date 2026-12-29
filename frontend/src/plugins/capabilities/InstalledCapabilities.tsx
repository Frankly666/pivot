import { useState, type ReactNode } from 'react'
import type { CapabilityView, CapabilityWrite, Tier } from '../../contracts/capabilities'
import type { MarketplaceItem, MarketplaceSnapshot } from '../../contracts/marketplace'
import type { KernelTransport } from '../../lib/transport'
import { PageNotice, PluginState } from '../shared/PluginPage'
import { errorText, useCatalog } from './useCatalog'
import './capabilities.css'

export type PublishItem = Pick<MarketplaceItem, 'kind' | 'slug' | 'name' | 'summary'> & {
  origin?: 'installed' | 'workspace' | 'user_home'
}
export interface InstalledProps {
  api: KernelTransport
  snapshot?: MarketplaceSnapshot
  revision: number
  query: string
  onChanged: () => void
  onPublish?: (item: PublishItem) => void
  onOpenDailyConfig?: (seed?: string) => void
  empty: ReactNode
}

type Kind = 'mcp' | 'skill'
export interface InstalledEntry {
  name: string
  slug: string
  summary?: string
  enabled: boolean
  auto_attach?: boolean
  access_tier?: Tier
  capability?: CapabilityView
}

async function readInstalled(api: KernelTransport, signal: AbortSignal) {
  const data = await api.capabilities(false, signal)
  if (!Array.isArray(data)) throw new Error('已安装列表响应无效。')
  return data
}

export function matches(item: Pick<InstalledEntry, 'name' | 'slug' | 'summary'>, query: string) {
  return [item.name, item.slug, item.summary].some(value => value?.toLowerCase().includes(query.trim().toLowerCase()))
}

export function useInstalled(kind: Kind, { api, revision, snapshot, onChanged, query, empty }: InstalledProps) {
  const { data, pending, failure } = useCatalog(api, revision, readInstalled)
  const [writing, setWriting] = useState(false)
  const [error, setError] = useState('')
  const entries = new Map<string, InstalledEntry>()
  for (const item of snapshot?.items ?? []) {
    if (item.kind === kind && item.installed) entries.set(item.slug, item)
  }
  for (const entry of snapshot?.custom_installed ?? []) {
    if (entry.kind === kind) entries.set(entry.slug, entry)
  }
  for (const entry of data ?? []) {
    if (entry.kind === kind && entry.installed !== false) entries.set(entry.slug, { ...entry, capability: entry })
  }
  async function write(slug: string, change: CapabilityWrite) {
    if (writing) return false
    setWriting(true)
    setError('')
    try {
      await api.writeCapability(kind, slug, change)
      onChanged()
      return true
    } catch (cause) {
      setError(errorText(cause, '保存失败，请重试。'))
      return false
    } finally { setWriting(false) }
  }
  const notice = failure && <PageNotice tone="danger" role="alert" action={<button type="button" className="p2p-btn"
    onClick={onChanged}>重新读取</button>}>{errorText(failure.cause, '读取已安装列表失败。')}</PageNotice>
  const vacant = !data && pending ? <PluginState variant="loading" compact title="正在读取已安装列表…" />
    : failure || !snapshot ? null : query.trim() ? <PluginState variant="empty" compact title="没有匹配的结果" description="请试试其他关键词。" /> : empty
  return { entries, notice, vacant, write, error, clearError: () => setError(''), busy: writing || pending }
}

export function CapabilityControls({ entry, busy, write }: {
  entry: InstalledEntry; busy: boolean; write: ReturnType<typeof useInstalled>['write']
}) {
  return <div className="caps">
    <div className="cap-toggles">
      {([['enabled', '启用'], ['auto_attach', '自动装配']] as const).map(([field, label]) =>
        <span className="cap-toggle" key={field}>{label}
          {entry[field] === undefined ? '状态未知' : <button type="button" role="switch" className="cap-switch" aria-label={entry.name + ' ' + label}
            aria-checked={entry[field]} disabled={busy}
            onClick={() => void write(entry.slug, { method: 'PATCH', body: { [field]: !entry[field] } })} />}
        </span>)}
    </div>
  </div>
}
