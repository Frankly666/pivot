import { useEffect, useState } from 'react'
import { BookOpen, ChevronDown, ChevronRight, Library, Plus, Server, SquareTerminal, Trash2 } from 'lucide-react'
import type { CapabilityDefinition, CapabilityView, CapabilityWrite, Kind } from '../../contracts/capabilities'
import { isCloud } from '../../lib/cloud'
import type { KernelTransport } from '../../lib/transport'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import type { ScreenProps } from '../../registry/types'
import { PageNotice, PluginPage, PluginState, StatusDot } from '../shared/PluginPage'
import { blank, metadata, tiers } from './definitions'
import { CloudCapabilitiesPage } from './CloudCapabilities'
import { Editor } from './Editor'
import ToolboxDialog from './ToolboxDialog'
import './capabilities.css'

const keyOf = (entry: CapabilityDefinition) => `${entry.kind}/${entry.slug}`
const title = (entry: CapabilityView) => entry.kind === 'skill' ? '技能' : entry.kind === 'tool' ? '本地 Tool' : entry.executable ? 'stdio MCP' : 'HTTP MCP'
const errorText = (err: unknown) => err instanceof Error ? err.message : '请求失败，请重试'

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
    <section className="cap-guide" data-capabilities-guide="" aria-label="插件与能力中心">
      <div className="cap-guide__copy">
        <strong>插件与能力中心</strong>
        <p>插件、MCP、Skill 与商城源统一在左侧「插件」导航中安装、发布和管理。</p>
        <small>本页保留私有草稿、工具箱导入、对话协助，以及本地启用、自动装配和环境就绪状态。</small>
      </div>
      {onOpenDailyConfig && <button type="button" className="p2p-btn p2p-btn--ghost" data-capabilities-guide-action="" disabled={busy}
        onClick={() => onOpenDailyConfig('列出当前已安装的插件、MCP 和 Skill，并检查本地环境是否就绪。')}>对话协助</button>}
    </section>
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
