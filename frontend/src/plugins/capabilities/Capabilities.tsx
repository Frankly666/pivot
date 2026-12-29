import { useEffect, useState } from 'react'
import { BookOpen, ChevronDown, ChevronRight, Library, Plus, Server, SquareTerminal, Trash2 } from 'lucide-react'
import type { CapabilityDefinition, CapabilityView, CapabilityWrite, Kind } from '../../contracts/capabilities'
import { isCloud, isIntranetHttp } from '../../lib/cloud'
import type { KernelTransport, CloudCapability, CloudCapabilities } from '../../lib/transport'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import type { ScreenProps } from '../../registry/types'
import { PageNotice, PluginPage, PluginState, StatusDot } from '../shared/PluginPage'
import { blank, metadata, tiers } from './definitions'
import { Editor } from './Editor'
import ToolboxDialog from './ToolboxDialog'
import './capabilities.css'

const keyOf = (entry: CapabilityDefinition) => `${entry.kind}/${entry.slug}`
const title = (entry: CapabilityView) => entry.kind === 'skill' ? '技能' : entry.kind === 'tool' ? '本地 Tool' : entry.executable ? 'stdio MCP' : 'HTTP MCP'
const errorText = (err: unknown) => err instanceof Error ? err.message : '请求失败，请重试'
const cloudKeyOf = (entry: Pick<CloudCapability, 'kind' | 'slug'>) => `${entry.kind}/${entry.slug}`
const kindLabel = (kind: Kind) => kind === 'skill' ? '技能' : kind === 'tool' ? '本地 Tool' : 'MCP'
const sourceLabel = (source: string) => source === 'builtin' ? '内置' : source === 'intranet-http' ? '内网发布'
  : source === 'user' ? '本机用户' : '来源未知'

export default function Capabilities(props: Partial<ScreenProps>) {
  return isCloud() ? <CloudCapabilitiesPage transport={props.transport} /> : <LocalCapabilities transport={props.transport} onOpenDailyConfig={props.mission?.onOpenDailyConfig} />
}

function LocalCapabilities({ transport: injectedTransport, onOpenDailyConfig }: { readonly transport?: KernelTransport; readonly onOpenDailyConfig?: (seed?: string) => void }) {
  const [toolbox, openToolbox] = useState<'import' | 'library'>()
  const api = useSharedTransport(injectedTransport)
  const [library, setLibrary] = useState<CapabilityView[]>()
  const [catalog, setCatalog] = useState<CapabilityView[]>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, refresh] = useState(0)
  const [open, show] = useState('')
  const [more, expand] = useState<Record<string, boolean>>({})
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    let timedOut = false
    const timeout = window.setTimeout(() => {
      timedOut = true
      controller.abort('timeout')
    }, 15_000)
    setError('')
    void Promise.all([api.capabilities(false, signal), api.capabilities(true, signal)]).then(([rows, builtins]) => {
      if (!signal.aborted) {
        setLibrary(Array.isArray(rows) ? rows : [])
        setCatalog(Array.isArray(builtins) ? builtins : [])
      }
    }).catch(err => { if (!signal.aborted || timedOut) setError(timedOut ? '读取能力库超时，请重试' : errorText(err)) })
      .finally(() => window.clearTimeout(timeout))
    return () => { window.clearTimeout(timeout); controller.abort() }
  }, [api, reload])
  function toggle(key: string) { setError(''); show(open === key ? '' : key) }
  async function write(entry: CapabilityDefinition, change: CapabilityWrite, editing = false) {
    if (busy) return
    if (change.method === 'PUT' && !editing && Array.isArray(library) && library.some(c => keyOf(c) === keyOf(entry))) {
      setError('该标识已存在，请从列表中编辑或更换标识')
      return
    }
    setBusy(true); setError('')
    try {
      await api.writeCapability(entry.kind, entry.slug, change)
      if (open !== 'catalog' && change.method !== 'PATCH') show('')
      try {
        const [rows, builtins] = await Promise.all([api.capabilities(), api.capabilities(true)])
        setLibrary(Array.isArray(rows) ? rows : [])
        setCatalog(Array.isArray(builtins) ? builtins : [])
      } catch { setLibrary(undefined); setError('已提交，列表刷新失败，请重新读取') }
    } catch (cause) { setError(errorText(cause)) }
    finally { setBusy(false) }
  }
  function edit(kind: Kind, entry?: CapabilityView) {
    const builtin = entry && catalog?.find(b => b.slug === entry.slug && b.kind === entry.kind && b.sha256 === entry.sha256)
    const initial = entry ? { ...metadata(entry), content: builtin?.content ?? undefined } : blank(kind)
    return <Editor key={keyOf(initial)} initial={initial} editing={!!entry} executable={entry?.executable} disabled={busy}
      onCancel={() => show('')} save={body => void write(body, { method: 'PUT', body }, !!entry)} />
  }
  function row(entry: CapabilityView, builtin = false) {
    const id = keyOf(entry)
    const Icon = entry.kind === 'skill' ? BookOpen : entry.kind === 'tool' ? SquareTerminal : Server
    const expanded = !builtin && open === id
    const Arrow = expanded ? ChevronDown : ChevronRight
    const label = [title(entry), tiers[entry.access_tier], ...entry.executors, entry.executable && '仅本机安装',
      entry.env_keys.length && (entry.missing_env_keys?.length === 0 ? '控制端环境已就绪' : `控制端需配置 ${(entry.missing_env_keys ?? entry.env_keys).join(', ')}`), ...Object.entries(entry.worker_env ?? {}).map(([node, ready]) => `${node} · ${ready ? '已就绪' : '缺少配置'}`)].filter(Boolean).join(' · ')
    return <article key={id} data-capability={id}>
      <div className="cap-row">
        <span className="cap-icon"><Icon size={16} /></span>
        <div className="cap-meta">
          <div className="cap-meta__head"><strong>{entry.name}</strong><code>{entry.slug}</code></div>
          {entry.summary && <p title={entry.summary}>{entry.summary}</p>}
          <div className="cap-meta__meta">
            <StatusDot tone={entry.enabled ? 'ok' : 'neutral'}>{entry.enabled ? '已启用' : '已停用'}</StatusDot>
            {label && <span>{label}</span>}
          </div>
        </div>
        {builtin ? <div className="cap-actions">
          <button type="button" className="p2p-btn" disabled={busy || entry.installed} onClick={() => {
            const body = { ...metadata(entry), content: entry.content }
            void write(body, { method: 'PUT', body })
          }}>{entry.installed ? '已添加' : '添加'}</button>
        </div> : <>
          <div className="cap-toggles">
            {(['enabled', 'auto_attach'] as const).map(field => {
              const name = field === 'enabled' ? '启用' : '自动装配'
              return <span className="cap-toggle" key={field}><span className="cap-toggle__label">{name}</span>
                <button type="button" role="switch" aria-checked={entry[field]} aria-label={`${entry.name} ${name}`}
                  className="cap-switch" disabled={busy || expanded}
                  onClick={() => void write(entry, { method: 'PATCH', body: { [field]: !entry[field] } })} /></span>
            })}
          </div>
          <div className="cap-actions">
            <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon cap-icon-btn" aria-label={`编辑 ${entry.name}`}
              disabled={busy} aria-expanded={expanded} onClick={() => toggle(id)}><Arrow size={16} /></button>
            <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon cap-icon-btn" aria-label={`删除 ${entry.name}`}
              disabled={busy} onClick={() => toggle('delete/' + id)}><Trash2 size={16} /></button>
          </div>
        </>}
      </div>
      {expanded && edit(entry.kind, entry)}
      {!builtin && open === 'delete/' + id && <div className="cap-confirm" role="group" aria-label={`确认删除 ${entry.name}`}>
        <p>从能力库移除「{entry.name}」？</p>
        <div className="cap-confirm__actions">
          <button type="button" className="p2p-btn" disabled={busy} onClick={() => show('')}>取消</button>
          <button type="button" className="p2p-btn p2p-btn--danger" disabled={busy}
            onClick={() => void write(entry, { method: 'DELETE' })}>确认删除</button>
        </div>
      </div>}
    </article>
  }
  return <PluginPage embedded className="caps">
    <div className="tb-launch" data-toolbox="">
      <div className="tb-launch__text"><strong>工具箱</strong><p>导入 SKILL.md 或 HTTPS MCP 配置。在任务对话里输入 /skill 也能沉淀步骤。</p></div>
      <div className="tb-launch__actions">
        {onOpenDailyConfig && (
          <button type="button" className="p2p-btn" data-quick-config="" disabled={busy}
            onClick={() => onOpenDailyConfig('列出当前已安装的技能/MCP 和可添加的内置技能，帮我决定启用、停用或添加哪些。')}>
            对话协助
          </button>
        )}
        <button type="button" className="p2p-btn" data-toolbox-action="library" disabled={busy} onClick={() => openToolbox('library')}>私有草稿</button>
        <button type="button" className="p2p-btn p2p-btn--primary" data-toolbox-action="import" disabled={busy} onClick={() => openToolbox('import')}>导入技能或 MCP</button>
      </div>
    </div>
    {toolbox && <ToolboxDialog api={api} start={toolbox} onClose={() => openToolbox(undefined)} onPublished={() => refresh(n => n + 1)} />}
    <p className="cap-intro">启用后可供任务选择。开启自动装配后，符合权限和执行器要求的任务会默认加载该能力。</p>
    {error && !library && <PluginState variant="error" title="能力库读取失败" description={error}
      onRetry={() => refresh(n => n + 1)} retryLabel="重新读取" />}
    {error && library && <PageNotice tone="danger" role="alert"
      action={<button type="button" className="p2p-btn" disabled={busy} onClick={() => refresh(n => n + 1)}>重新读取</button>}>
      {error}
    </PageNotice>}
    {!library && !error && <PluginState variant="loading" compact title="正在读取能力库…" />}
    {library && (['skill', 'mcp'] as const).map(kind => {
      const skills = kind === 'skill'
      const safeLibrary = Array.isArray(library) ? library : []
      const items = safeLibrary.filter(c => (c.kind === 'skill') === skills)
      const adding = open === `new/${kind}`
      const Icon = skills ? BookOpen : Server
      const catalogOpen = skills && open === 'catalog'
      return <section key={kind} className="cap-section" aria-label={skills ? '技能库' : '工具与 MCP'}>
        <header className="cap-section__head">
          <h2>{skills ? '技能库' : '工具与 MCP'} <small>{items.length}</small></h2>
          <div className="cap-section__actions">
            {skills && <button type="button" className="p2p-btn p2p-btn--ghost" onClick={() => toggle('catalog')}
              aria-expanded={catalogOpen} disabled={busy}><Library size={16} />从内置目录添加</button>}
            <button type="button" className="p2p-btn" onClick={() => toggle(`new/${kind}`)}
              aria-expanded={adding} disabled={busy}><Plus size={16} />{skills ? '新建技能' : '添加工具'}</button>
          </div>
        </header>
        <div className="cap-list">
          {catalogOpen && <div className="cap-catalog">
            {catalog?.length ? catalog.map(c => row(c, true))
              : <PluginState compact variant="empty" title="暂无内置技能" description="内置目录更新后会显示在这里。" />}
          </div>}
          {adding && <>
            <p className="tb-manual-note">手工新建会直接加入工作区并启用。只想先保存私有草稿？请用上方「导入技能或 MCP」。</p>
            {edit(kind)}
          </>}
          {!items.length && !adding && !catalogOpen && <PluginState compact variant="empty" icon={Icon}
            title={skills ? '添加第一项技能' : '连接外部工具'}
            description={skills ? '从内置目录选择，或用 SKILL.md 定义任务步骤。' : '支持 HTTP、stdio MCP 和本地工具。密钥仅保存在执行节点。'} />}
          {(more[kind] ? items : items.slice(0, 5)).map(c => row(c))}
          {items.length > 5 && <button type="button" className="p2p-btn p2p-btn--ghost cap-more"
            onClick={() => expand({ ...more, [kind]: !more[kind] })}>{more[kind] ? '收起' : `展开更多 (${items.length - 5})`}</button>}
        </div>
      </section>
    })}
  </PluginPage>
}

type CloudTab = 'catalog' | 'drafts' | 'workspace'

function CloudCapabilitiesPage({ transport: injectedTransport }: { readonly transport?: KernelTransport }) {
  const api = useSharedTransport(injectedTransport)
  const [snapshot, setSnapshot] = useState<CloudCapabilities>()
  const [tab, setTab] = useState<CloudTab>('workspace')
  const [toolbox, openToolbox] = useState<'import' | 'library'>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [reload, refresh] = useState(0)
  const [renaming, setRenaming] = useState('')
  const [renameValue, setRenameValue] = useState('')
  const [deleting, setDeleting] = useState('')
  const intranet = isIntranetHttp()

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    let timedOut = false
    const timeout = window.setTimeout(() => {
      timedOut = true
      controller.abort('timeout')
    }, 15_000)
    setError('')
    void api.cloudCapabilities(signal).then(next => {
      if (!signal.aborted) setSnapshot(next)
    }).catch(err => { if (!signal.aborted || timedOut) setError(timedOut ? '读取能力目录超时，请重试' : errorText(err)) })
      .finally(() => window.clearTimeout(timeout))
    return () => { window.clearTimeout(timeout); controller.abort() }
  }, [api, reload])

  async function readBack() {
    try {
      setSnapshot(await api.cloudCapabilities())
      return true
    } catch { return false }
  }

  async function manage(item: CloudCapability, action: 'rename' | 'enable' | 'disable' | 'delete', name?: string) {
    if (busy) return
    const id = cloudKeyOf(item)
    setBusy(`${action}:${id}`)
    setError('')
    try {
      await api.manageCapability(item, action, name)
      setRenaming('')
      setRenameValue('')
      setDeleting('')
      if (!await readBack()) setError('已提交，列表刷新失败，请重新读取。')
    } catch (cause) {
      const refreshed = await readBack()
      setError(errorText(cause) + (refreshed ? '' : ' 重新读取也失败，请稍后重试。'))
    } finally { setBusy('') }
  }

  function cloudRow(item: CloudCapability, catalog: boolean) {
    const id = cloudKeyOf(item)
    const Icon = item.kind === 'skill' ? BookOpen : item.kind === 'tool' ? SquareTerminal : Server
    const allowed = new Set(item.allowed_actions)
    const canManage = !catalog && intranet && !!snapshot?.can_manage
    const canRename = canManage && allowed.has('rename')
    const canToggle = canManage && (item.enabled ? allowed.has('disable') : allowed.has('enable'))
    const canDelete = canManage && allowed.has('delete')
    const label = catalog
      ? [tiers[item.access_tier], item.installed ? '已添加' : '未添加'].join(' · ')
      : [kindLabel(item.kind), tiers[item.access_tier], sourceLabel(item.source),
          item.version ? `版本 ${item.version}` : '旧记录',
          item.auto_attach ? '自动装配' : '不自动装配', item.executable ? '可执行定义' : ''].filter(Boolean).join(' · ')
    return <article key={id} data-capability={id} aria-busy={busy.endsWith(':' + id) || undefined}>
      <div className="cap-row">
        <span className="cap-icon"><Icon size={16} /></span>
        <div className="cap-meta">
          <div className="cap-meta__head"><strong>{item.name}</strong><code>{item.slug}</code></div>
          {item.summary && <p title={item.summary}>{item.summary}</p>}
          <div className="cap-meta__meta">
            <StatusDot tone={item.enabled ? 'ok' : 'neutral'}>{item.enabled ? '已启用' : '已停用'}</StatusDot>
            {label && <span>{label}</span>}
          </div>
        </div>
        {(canRename || canToggle || canDelete) && <div className="cap-actions">
          {canRename && <button type="button" className="p2p-btn" disabled={!!busy} aria-label={`改名 ${item.name}`}
            aria-expanded={renaming === id} onClick={() => {
              setDeleting('')
              setRenaming(renaming === id ? '' : id)
              setRenameValue(renaming === id ? '' : item.name)
            }}>改名</button>}
          {canToggle && <button type="button" className="p2p-btn" disabled={!!busy}
            aria-label={`${item.enabled ? '停用' : '启用'} ${item.name}`}
            onClick={() => void manage(item, item.enabled ? 'disable' : 'enable')}>{item.enabled ? '停用' : '启用'}</button>}
          {canDelete && <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon cap-icon-btn" disabled={!!busy}
            aria-label={`删除 ${item.name}`} onClick={() => {
              setRenaming('')
              setRenameValue('')
              setDeleting(deleting === id ? '' : id)
            }}><Trash2 size={16} /></button>}
        </div>}
      </div>
      {canRename && renaming === id && <form className="cap-form cap-form--inline" onSubmit={event => {
        event.preventDefault()
        void manage(item, 'rename', renameValue)
      }}>
        <label>显示名称<input maxLength={60} autoComplete="off" disabled={!!busy} value={renameValue}
          onChange={event => setRenameValue(event.target.value)} /></label>
        <footer><button type="button" className="p2p-btn" disabled={!!busy} onClick={() => setRenaming('')}>取消</button>
          <button type="submit" className="p2p-btn p2p-btn--primary" disabled={!!busy || !renameValue.trim()}>保存名称</button></footer>
      </form>}
      {canDelete && deleting === id && <div className="cap-confirm" role="group" aria-label={`确认删除 ${item.name}`}>
        <p>从工作区删除「{item.name}」？仅删除工作区记录，正文仍保留。</p>
        <div className="cap-confirm__actions">
          <button type="button" className="p2p-btn" disabled={!!busy} onClick={() => setDeleting('')}>取消</button>
          <button type="button" className="p2p-btn p2p-btn--danger" disabled={!!busy}
            onClick={() => void manage(item, 'delete')}>确认删除</button>
        </div>
      </div>}
    </article>
  }

  const canDraft = intranet && !!snapshot?.can_draft
  return <PluginPage embedded className="caps">
    <div className="cap-tabs" role="tablist" aria-label="工具与技能视图">
      {([['catalog', '目录'], ['drafts', '私有草稿'], ['workspace', '工作区']] as const).map(([key, text]) =>
        <button key={key} type="button" role="tab" aria-selected={tab === key}
          onClick={() => setTab(key)}>{text}</button>)}
    </div>
    {!intranet && snapshot && <PageNotice tone="wait" icon={Library}>
      普通云端会话仅可查看目录与工作区；私有草稿和工作区管理仅对受保护的内网主人工作台开放。
    </PageNotice>}
    {error && !snapshot && <PluginState variant="error" title="能力目录读取失败" description={error}
      onRetry={() => refresh(n => n + 1)} retryLabel="重新读取" />}
    {error && snapshot && <PageNotice tone="danger" role="alert"
      action={<button type="button" className="p2p-btn" disabled={!!busy} onClick={() => refresh(n => n + 1)}>重新读取</button>}>
      {error}
    </PageNotice>}
    {!snapshot && !error && <PluginState variant="loading" compact title="正在读取能力目录…" />}
    {canDraft && toolbox && <ToolboxDialog api={api} start={toolbox} onClose={() => openToolbox(undefined)}
      onPublished={() => refresh(n => n + 1)} />}
    {snapshot && tab === 'catalog' && <section className="cap-section" aria-label="目录">
      <header className="cap-section__head"><h2>目录 <small>{snapshot.catalog.length}</small></h2></header>
      <p className="cap-intro">内置能力在云端为只读目录，不会自动安装、执行或返回正文。</p>
      {snapshot.catalog.length ? <div className="cap-list">{snapshot.catalog.map(item => cloudRow(item, true))}</div>
        : <PluginState compact variant="empty" title="暂无内置技能" description="当前实例没有可展示的内置目录项。" />}
    </section>}
    {snapshot && tab === 'drafts' && <section className="cap-section" aria-label="私有草稿">
      <header className="cap-section__head"><h2>私有草稿 <small>{canDraft ? '内网主人' : '只读'}</small></h2></header>
      {canDraft ? <>
        <div className="tb-launch" data-toolbox="">
          <div className="tb-launch__text"><strong>工具箱</strong><p>导入 SKILL.md 或单个 HTTPS MCP 声明，先存私有草稿；只有 Skill 可继续确认加入工作区。</p></div>
          <div className="tb-launch__actions">
            <button type="button" className="p2p-btn" data-toolbox-action="library" disabled={!!busy} onClick={() => openToolbox('library')}>私有草稿</button>
            <button type="button" className="p2p-btn p2p-btn--primary" data-toolbox-action="import" disabled={!!busy} onClick={() => openToolbox('import')}>导入技能或 MCP</button>
          </div>
        </div>
        <p className="cap-intro">草稿仅主人可见，单份上限 16 KiB。MCP 仅保存 HTTPS 声明，不探测、不发布。</p>
      </> : <div className="cap-readonly">
        <strong>普通云端会话只读</strong>
        <p>私有草稿、导入与发布需在受保护的内网主人工作台操作，这里不提供导入入口。</p>
      </div>}
    </section>}
    {snapshot && tab === 'workspace' && <section className="cap-section" aria-label="工作区">
      <header className="cap-section__head"><h2>工作区 <small>{snapshot.workspace.length}</small></h2></header>
      {intranet ? <p className="cap-intro">仅内网发布、只读且默认停用的 Skill 支持改名、明确启停与确认删除；不会自动装配。</p>
        : <p className="cap-intro">普通云端会话仅可查看工作区，不提供改名、启停或删除操作。</p>}
      {snapshot.workspace.length ? <div className="cap-list">{snapshot.workspace.map(item => cloudRow(item, false))}</div>
        : <PluginState compact variant="empty" title="工作区暂无能力"
          description={intranet ? '可在「私有草稿」中导入并确认发布只读 Skill。' : '当前没有已添加的能力。'} />}
    </section>}
  </PluginPage>
}
