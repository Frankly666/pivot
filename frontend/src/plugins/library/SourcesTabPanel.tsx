import { useRef, useState, type FormEvent } from 'react'
import type { MarketplaceItem, MarketplaceSnapshot, MarketplaceSource, MarketplaceUpdatePolicy } from '../../contracts/marketplace'
import type { KernelTransport } from '../../lib/transport'
import { pushStatusToast } from '../../ui/CraftToast'
import { StatusDot } from '../shared/PluginPage'
import { CraftPopconfirm } from '../../ui/CraftPopconfirm'

type SourceRequest = Parameters<KernelTransport['addMarketplaceSource']>[0]
type SourcesTabProps = { api: KernelTransport; snapshot: MarketplaceSnapshot; onChanged: () => void }

const sourceKinds = { http: 'HTTPS 独立源', local_dir: '本机目录', builtin: '内置源' }
const itemKinds = { skill: 'Skill', mcp: 'MCP', plugin: '插件' }

function useSourceAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function run(action: () => Promise<void>, fallback: string, token = '') {
    if (busy) return false
    setBusy(true)
    setError('')
    try {
      await action()
      return true
    } catch (cause) {
      const message = cause instanceof Error && cause.message ? cause.message : fallback
      setError(token ? message.split(token).join('••••') : message)
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run }
}

export function SourceForm({ busy, onAddSource }: {
  busy: boolean
  onAddSource: (req: SourceRequest) => Promise<void>
}) {
  const [kind, setKind] = useState<SourceRequest['kind']>('http')
  const [name, setName] = useState('')
  const [location, setLocation] = useState('')
  const password = useRef<HTMLInputElement>(null)
  const action = useSourceAction()
  const pending = busy || action.busy
  const locationLabel = kind === 'http' ? 'HTTPS 目录 URL' : '本机工作区目录'

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (pending || !name.trim() || !location.trim()) return
    const token = password.current?.value ?? ''
    const added = await action.run(async () => {
      const address = location.trim()
      if (kind === 'http') {
        if (!URL.canParse(address) || !/^https:\/\//i.test(address)) throw new Error('请输入 HTTPS 目录 URL。')
        const url = new URL(address)
        if (url.username || url.password) throw new Error('请移除 URL 中的账号和密码，使用单独的发布令牌。')
      }
      await onAddSource({ name: name.trim(), kind, location: address, ...(token ? { publish_token: token } : {}) })
    }, '订阅商城源失败', token)
    if (added) {
      setName('')
      setLocation('')
      if (password.current) password.current.value = ''
    }
  }

  return <form className="mp-section-box mp-source-form" aria-label="订阅新商城源" onSubmit={submit}>
    <h3>订阅新商城源</h3>
    <div className="mp-seg" role="group" aria-label="源类型">
      {([['http', 'HTTPS 目录 URL'], ['local_dir', '本机工作区目录']] as const).map(([value, label]) =>
        <button key={value} type="button" aria-pressed={kind === value} disabled={pending}
          onClick={() => setKind(value)}>{label}</button>)}
    </div>
    <input className="mp-input" aria-label="商城源名称" placeholder="商城源名称" required disabled={pending}
      value={name} onChange={event => setName(event.target.value)} />
    <input className="mp-input" aria-label={locationLabel} placeholder={locationLabel} required disabled={pending}
      type={kind === 'http' ? 'url' : 'text'} value={location} onChange={event => setLocation(event.target.value)} />
    {kind === 'http' && <input className="mp-input" type="password" autoComplete="new-password" ref={password} disabled={pending}
      aria-label="发布令牌（可选）" placeholder="发布令牌（可选）" />}
    {action.error && <p className="mp-error" role="alert">{action.error}</p>}
    <button className="p2p-btn p2p-btn--primary" type="submit" disabled={pending || !name.trim() || !location.trim()}>
      订阅商城源
    </button>
  </form>
}

export function UpdatePolicy({ busy, policy, onPolicyChange }: {
  busy: boolean
  policy: MarketplaceUpdatePolicy
  onPolicyChange: (policy: MarketplaceUpdatePolicy) => void
}) {
  return <section className="mp-section-box">
    <h3>更新策略</h3>
    <div className="mp-seg" role="group" aria-label="更新策略">
      {([['auto', '自动更新'], ['manual', '仅手动']] as const).map(([value, label]) =>
        <button key={value} type="button" disabled={busy} aria-pressed={policy === value}
          onClick={() => { if (policy !== value) onPolicyChange(value) }}>{label}</button>)}
    </div>
  </section>
}

function SourceCard({ api, source, items, onChanged }: Pick<SourcesTabProps, 'api' | 'onChanged'> & {
  source: MarketplaceSource
  items: readonly MarketplaceItem[]
}) {
  const [editing, setEditing] = useState(false)
  const password = useRef<HTMLInputElement>(null)
  const action = useSourceAction()

  function changeToken(token: string) {
    return action.run(async () => {
      const response = await api.setMarketplaceSourceToken(source.id, token)
      pushStatusToast(token ? (response.can_publish ? '已配置发布令牌' : '已保存令牌，商城源仍为只读') : '已清除发布令牌')
      setEditing(false)
      onChanged()
    }, '更新发布令牌失败', token)
  }

  function saveToken(event: FormEvent) {
    event.preventDefault()
    const token = password.current?.value
    if (token) void changeToken(token)
  }

  function unpublish(item: MarketplaceItem) {
    return action.run(async () => {
      const result = await api.unpublishFromMarketplace(source.id, item.kind, item.slug)
      if (!result.ok) throw new Error('从商城下架失败')
      pushStatusToast(result.deleted ? '已从商城下架' : '该条目已不在商城中')
      onChanged()
    }, '从商城下架失败')
  }

  function remove() {
    return action.run(async () => {
      const result = await api.removeMarketplaceSource(source.id)
      pushStatusToast(result.deleted ? '已移除商城源' : '该商城源已不存在')
      onChanged()
    }, '移除商城源失败')
  }

  return <article className="mp-card" aria-label={source.name}>
    <div className="mp-card__body">
      <div className="mp-card__head"><strong>{source.name}</strong></div>
      <div className="mp-actions">
        <span className="mp-tag">{sourceKinds[source.kind]}</span>
        <span className="mp-tag">{source.count} 项</span>
        <StatusDot tone={source.error ? 'danger' : source.enabled ? 'ok' : 'neutral'}>
          {source.error ? '读取异常' : source.enabled ? '正常' : '已停用'}
        </StatusDot>
        <span className="mp-tag">{source.can_publish ? '可发布' : '只读'}</span>
      </div>
      <span className="mp-card__sub" title={source.location}>{source.location}</span>
      {source.error && <p className="mp-error">{source.error}</p>}
      <details className="mp-section-box">
        <summary>已发布内容</summary>
        {items.length ? <ul className="mp-stack">{items.map(item => <li key={item.id} className="mp-actions">
          <span>{item.name}</span><span className="mp-tag">{itemKinds[item.kind]}</span>
          {item.version && <span>{item.version}</span>}
          {source.can_publish && <button className="p2p-btn mp-danger-btn" type="button" disabled={action.busy}
            onClick={() => void unpublish(item)}>从商城下架</button>}
        </li>)}</ul> : <p>{source.error ? '暂时无法读取此源的内容。' : '暂无已发布内容。'}</p>}
      </details>
      {editing && <form className="mp-source-form" onSubmit={saveToken} aria-label="配置发布令牌">
        <input ref={password} className="mp-input" type="password" autoComplete="new-password" required
          aria-label="新发布令牌" placeholder="新发布令牌" disabled={action.busy} />
        <div className="mp-actions">
          <button className="p2p-btn p2p-btn--primary" type="submit" disabled={action.busy}>保存令牌</button>
          <button className="p2p-btn" type="button" disabled={action.busy} onClick={() => setEditing(false)}>取消</button>
        </div>
      </form>}
      {action.error && <p className="mp-error" role="alert">{action.error}</p>}
    </div>
    {source.kind !== 'builtin' && <footer className="mp-card__foot">
      <div className="mp-actions">
        {source.kind === 'http' && !editing && <button className="p2p-btn" type="button" disabled={action.busy}
          onClick={() => setEditing(true)}>配置发布令牌</button>}
        {source.kind === 'http' && (editing || source.can_publish) && <button className="p2p-btn" type="button" disabled={action.busy}
          onClick={() => void changeToken('')}>清除令牌</button>}
        <CraftPopconfirm title={`移除「${source.name}」？`} description="移除后不会删除本机文件，但商城内容将不再同步。"
          onConfirm={async () => { await remove() }} trigger={<button className="p2p-btn mp-danger-btn" type="button" disabled={action.busy}>移除源</button>} />
      </div>
    </footer>}
  </article>
}

export function SourcesTabPanel({ api, snapshot, onChanged }: SourcesTabProps) {
  const policyAction = useSourceAction()

  async function addSource(req: SourceRequest) {
    await api.addMarketplaceSource(req)
    pushStatusToast('已订阅商城源')
    onChanged()
  }

  return <div className="mp-stack">
    <section className="mp-section-box" aria-label="已订阅商城源">
      <h3>已订阅商城源</h3>
      {snapshot.sources.length ? <div className="mp-grid">
        {snapshot.sources.map(source => <SourceCard key={source.id} source={source} api={api} onChanged={onChanged}
          items={snapshot.items.filter(item => item.catalog_id === source.id)} />)}
      </div> : <p>尚未订阅商城源。填写下方表单即可订阅。</p>}
    </section>
    <SourceForm busy={false} onAddSource={addSource} />
    <UpdatePolicy policy={snapshot.update_policy} busy={policyAction.busy} onPolicyChange={policy => {
      void policyAction.run(async () => {
        await api.setMarketplacePolicy(policy)
        onChanged()
      }, '保存更新策略失败')
    }} />
    {policyAction.error && <p className="mp-error" role="alert">{policyAction.error}</p>}
  </div>
}
