import { useEffect, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import type { McpLiveServer } from '../../contracts/marketplace'
import type { KernelTransport } from '../../lib/transport'
import { PageNotice, StatusDot } from '../shared/PluginPage'
import { CapabilityControls, matches, useInstalled, type InstalledProps } from '../capabilities/InstalledCapabilities'
import { MarketplaceCover } from '../capabilities/MarketplaceCover'
import { errorText, useCatalog } from '../capabilities/useCatalog'
import { CraftPopconfirm } from '../../ui/CraftPopconfirm'
import { pushStatusToast } from '../../ui/CraftToast'
import { triggerOptimisticShake } from '../../ui/waitingMotion'

function OptimisticControls({ entry, busy, write }: Pick<React.ComponentProps<typeof CapabilityControls>, 'entry' | 'busy' | 'write'>) {
  const [values, setValues] = useState({ enabled: entry.enabled, auto_attach: entry.auto_attach })
  useEffect(() => setValues({ enabled: entry.enabled, auto_attach: entry.auto_attach }), [entry.enabled, entry.auto_attach])
  async function toggle(field: 'enabled' | 'auto_attach') {
    const previous = values[field]
    const next = !previous
    setValues(current => ({ ...current, [field]: next }))
    const ok = await write(entry.slug, { method: 'PATCH', body: { [field]: next } })
    if (!ok) {
      setValues(current => ({ ...current, [field]: previous }))
      triggerOptimisticShake(document.querySelector<HTMLElement>(`[data-mcp="${entry.slug}"]`))
      pushStatusToast('切换失败，可重试', 'danger')
    }
  }
  return <div className="caps"><div className="cap-toggles">
    {([['enabled', '启用'], ['auto_attach', '自动装配']] as const).map(([field, label]) => <span className="cap-toggle" key={field}>{label}
      <button type="button" role="switch" className="cap-switch" aria-label={entry.name + ' ' + label} aria-checked={values[field]} disabled={busy} onClick={() => void toggle(field)} />
    </span>)}
  </div></div>
}

async function readTools(api: KernelTransport, signal: AbortSignal, force: boolean): Promise<readonly McpLiveServer[]> {
  const servers = await api.fetchLiveMcpTools(force, signal)
  if (!Array.isArray(servers)) throw new Error('连接检测响应无效。')
  return servers
}

function Probe({ server, enabled, pending, failed }: {
  server?: McpLiveServer; enabled: boolean; pending: boolean; failed: boolean
}) {
  if (pending && server?.status !== 'ready') return <StatusDot tone="neutral">检测中…</StatusDot>
  if (failed) return <StatusDot tone="danger">连接异常</StatusDot>
  if (!server) return <StatusDot tone="neutral">{enabled ? '暂无检测结果' : '已停用'}</StatusDot>
  if (server.status === 'missing_env') return <StatusDot tone="wait">缺少环境变量 · {server.missing_env_keys.join('、')}</StatusDot>
  if (server.status === 'error') return <>
    <StatusDot tone="danger">连接异常</StatusDot>
    {server.error && <p className="mp-error" role="alert">{server.error}</p>}
  </>
  return <>
    <StatusDot tone={pending ? 'neutral' : 'ok'}>{pending ? '检测中…' : '已连接 · ' + server.tools.length + ' 工具'}</StatusDot>
    <details className="mp-disclosure">
      <summary><ChevronRight size={13} className="mp-disclosure__chev" aria-hidden /><span>实时工具清单</span></summary>
      {pending && <p role="status">正在更新，暂时显示上次检测结果。</p>}
      {server.tools.length ? <ul className="mp-stack">{server.tools.map(tool => <li key={tool.name}>
        <strong>{tool.name}</strong><p className="mp-card__desc">{tool.description}</p>
      </li>)}</ul> : <p className="mp-card__desc">服务未返回工具。</p>}
    </details>
  </>
}

export function McpTabPanel(props: InstalledProps) {
  const { api, onPublish, query, revision } = props
  const { entries, notice, vacant, write, error, busy } = useInstalled('mcp', props)
  const [probe, setProbe] = useState(0)
  const { data, pending, failure } = useCatalog(api, revision + probe, readTools)
  const live = new Map(data?.map(server => [server.slug, server]))
  for (const server of live.values()) {
    if (!entries.has(server.slug)) entries.set(server.slug, server)
  }
  const filtered = [...entries.values()].filter(entry => matches(entry, query) ||
    live.get(entry.slug)?.tools.some(tool => tool.name.toLowerCase().includes(query.trim().toLowerCase())))
  return <div className="mp-stack">
    {notice}
    {error && <PageNotice tone="danger" role="alert">{error}</PageNotice>}
    {failure && <PageNotice tone="danger" role="alert" action={<button className="p2p-btn" type="button"
      onClick={() => setProbe(n => n + 1)}>检测连接</button>}>连接异常 · {errorText(failure.cause, '无法读取实时工具。')}</PageNotice>}
    {!filtered.length ? (pending ? <p role="status">检测中…</p> : !failure && vacant) :
      <div className="mp-grid">{filtered.map(entry => {
        const { slug, name, summary = '' } = entry
        const server = live.get(slug)
        return <article className="mp-card craft-stagger-item" key={slug} data-mcp={slug} data-kubai-trigger="" style={{ '--sk-index': filtered.indexOf(entry) } as React.CSSProperties}>
          <MarketplaceCover item={{ kind: 'mcp', name, slug, badge: server?.type ? server.type.toUpperCase() : 'MCP' }} />
          <div className="mp-card__body">
            <div className="mp-card__head">
              <strong className="mp-card__title">{name}</strong>
              {server?.type && <span className="mp-tag">{server.type}</span>}
            </div>
            {name !== slug && <code>{slug}</code>}
            {summary && <p className="mp-card__desc mp-card__desc--clamp">{summary}</p>}
            <Probe server={server} enabled={entry.enabled} pending={pending} failed={!!failure} />
            <OptimisticControls entry={entry} busy={busy} write={write} />
          </div>
          <footer className="mp-card__foot">
            <div className="mp-foot-links">
              <button type="button" className="mp-ghost-btn" disabled={pending} onClick={() => setProbe(n => n + 1)}>检测连接</button>
              {onPublish && <button type="button" className="mp-ghost-btn"
                onClick={() => onPublish({ kind: 'mcp', slug, name, summary, origin: 'installed' })}>上架到商城</button>}
            </div>
            <CraftPopconfirm title={`卸载「${name}」？`} description="这会移除本机的 MCP 配置。"
              onConfirm={async () => { await write(slug, { method: 'DELETE' }) }} trigger={<button type="button" className="mp-ghost-btn mp-ghost-btn--danger" disabled={busy}>卸载</button>} />
          </footer>
        </article>
      })}</div>}
  </div>
}
