import { useEffect, useState } from 'react'
import { BookOpen, ChevronDown, ChevronRight, Library, Plus, Server, SquareTerminal, Trash2 } from 'lucide-react'
import type { CapabilityDefinition, CapabilityView, CapabilityWrite, Kind } from '../../contracts/capabilities'
import { KernelTransport } from '../../lib/transport'
import { blank, metadata, tiers } from './definitions'
import { Editor } from './Editor'
import ToolboxDialog from './ToolboxDialog'
import './capabilities.css'

const keyOf = (entry: CapabilityDefinition) => `${entry.kind}/${entry.slug}`
const title = (entry: CapabilityView) => entry.kind === 'skill' ? '技能' : entry.kind === 'tool' ? '本地 Tool' : entry.executable ? 'stdio MCP' : 'HTTP MCP'
const errorText = (err: unknown) => err instanceof Error ? err.message : '请求失败，请重试'

export default function Capabilities() {
  const [toolbox, openToolbox] = useState<'import' | 'library'>()
  const [api] = useState(() => new KernelTransport())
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
    setError('')
    void Promise.all([api.capabilities(false, signal), api.capabilities(true, signal)]).then(([rows, builtins]) => {
      if (!signal.aborted) { setLibrary(rows); setCatalog(builtins) }
    }).catch(err => { if (!signal.aborted) setError(errorText(err)) })
    return () => controller.abort()
  }, [api, reload])
  function toggle(key: string) { setError(''); show(open === key ? '' : key) }
  async function write(entry: CapabilityDefinition, change: CapabilityWrite, editing = false) {
    if (busy) return
    if (change.method === 'PUT' && !editing && library?.some(c => keyOf(c) === keyOf(entry))) {
      setError('该标识已存在，请从列表中编辑或更换标识')
      return
    }
    setBusy(true); setError('')
    try {
      await api.writeCapability(entry.kind, entry.slug, change)
      if (open !== 'catalog' && change.method !== 'PATCH') show('')
      try {
        const [rows, builtins] = await Promise.all([api.capabilities(), api.capabilities(true)])
        setLibrary(rows); setCatalog(builtins)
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
      entry.env_keys.length && (entry.missing_env_keys?.length === 0 ? '控制端环境已就绪' : `控制端需配置 ${(entry.missing_env_keys ?? entry.env_keys).join(', ')}`), ...Object.entries(entry.worker_env ?? {}).map(([node, ready]) => `${node} · ${ready ? '已就绪' : '缺少配置'}`), !entry.enabled && '已停用'].filter(Boolean).join(' · ')
    return <article key={id}>
      <div className="cap-row">
        <span className="cap-icon"><Icon size={16} /></span>
        <div className="cap-meta"><strong>{entry.name}</strong> <code>{entry.slug}</code>
          {entry.summary && <p title={entry.summary}>{entry.summary}</p>}<small>{label}</small>
        </div>
        {builtin ? <button disabled={busy || entry.installed} onClick={() => {
          const body = { ...metadata(entry), content: entry.content }
          void write(body, { method: 'PUT', body })
        }}>{entry.installed ? '已添加' : '添加'}</button> : <>
          {(['enabled', 'auto_attach'] as const).map(field => {
            const name = field === 'enabled' ? '启用' : '自动装配'
            return <label key={field}>{name}<button role="switch" aria-checked={entry[field]} aria-label={`${entry.name} ${name}`}
              disabled={busy || expanded} onClick={() => void write(entry, { method: 'PATCH', body: { [field]: !entry[field] } })} /></label>
          })}
          <button className="icon" aria-label={`编辑 ${entry.name}`} disabled={busy} aria-expanded={expanded} onClick={() => toggle(id)}><Arrow size={16} /></button>
          <button className="icon" aria-label={`删除 ${entry.name}`} disabled={busy} onClick={() => toggle('delete/' + id)}><Trash2 size={14} /></button>
        </>}
      </div>
      {expanded && edit(entry.kind, entry)}
      {!builtin && open === 'delete/' + id && <footer>从能力库移除「{entry.name}」？
        <button disabled={busy} onClick={() => show('')}>取消</button>
        <button disabled={busy} className="remove" onClick={() => void write(entry, { method: 'DELETE' })}>确认删除</button>
      </footer>}
    </article>
  }
  return <div className="caps">
    <div className="tb-launch" data-toolbox="">
      <div><strong>工具箱</strong><p>导入 SKILL.md 或 HTTPS MCP 配置。在任务对话里输入 /skill 也能沉淀步骤。</p></div>
      <div><button type="button" data-toolbox-action="library" disabled={busy} onClick={() => openToolbox('library')}>私有草稿</button>
        <button type="button" data-toolbox-action="import" disabled={busy} onClick={() => openToolbox('import')}>导入技能或 MCP</button></div>
    </div>
    {toolbox && <ToolboxDialog api={api} start={toolbox} onClose={() => openToolbox(undefined)} onPublished={() => refresh(n => n + 1)} />}
    <p>启用后可供任务选择。开启自动装配后，符合权限和执行器要求的任务会默认加载该能力。</p>
    {error && <p role="alert">{error} <button disabled={busy} onClick={() => refresh(n => n + 1)}>重新读取</button></p>}
    {!library && !error && <p role="status">正在读取能力库…</p>}
    {library && (['skill','mcp'] as const).map(kind => {
      const skills = kind === 'skill'
      const items = library.filter(c => (c.kind === 'skill') === skills)
      const adding = open === `new/${kind}`
      const Icon = skills ? BookOpen : Server
      return <section key={kind}>
        <header><h2>{skills ? '技能库' : '工具与 MCP'} <small>{items.length}</small></h2>
          {skills && <button onClick={() => toggle('catalog')} aria-expanded={open === 'catalog'} disabled={busy}><Library size={14} />从内置目录添加</button>}
          <button onClick={() => toggle(`new/${kind}`)} aria-expanded={adding} disabled={busy}><Plus size={14} />{skills ? '新建技能' : '添加工具'}</button>
        </header>
        <div className="cap-list">
          {skills && open === 'catalog' && <div className="cap-catalog">{catalog?.length ? catalog.map(c => row(c, true)) : <p>暂无内置技能</p>}</div>}
          {adding && <><p className="tb-manual-note">手工新建会直接加入工作区并启用。只想先保存私有草稿？请用上方「导入技能或 MCP」。</p>{edit(kind)}</>}
          {!items.length && !adding && !(skills && open === 'catalog') && <div className="cap-row">
            <span className="cap-icon"><Icon size={16} /></span><div className="cap-meta">
              <strong>{skills ? '添加第一项技能' : '连接外部工具'}</strong>
              <p>{skills ? '从内置目录选择，或用 SKILL.md 定义任务步骤。' : '支持 HTTP、stdio MCP 和本地工具。密钥仅保存在执行节点。'}</p>
            </div>
          </div>}
          {(more[kind] ? items : items.slice(0, 5)).map(c => row(c))}
          {items.length > 5 && <button onClick={() => expand({ ...more, [kind]: !more[kind] })}>{more[kind] ? '收起' : `展开更多 (${items.length - 5})`}</button>}
        </div>
      </section>
    })}
  </div>
}
