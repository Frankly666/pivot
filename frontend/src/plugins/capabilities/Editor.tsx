import { useState } from 'react'
import type { CapabilityDefinition, Tier } from '../../contracts/capabilities'
import { CraftSelect } from '../../ui/CraftSelect'
import { commandArgs, keys, localConsole, parsePaste, parseServer, split, tiers } from './definitions'

interface Props {
  initial: CapabilityDefinition
  editing?: boolean
  executable?: boolean
  disabled: boolean
  onCancel: () => void
  save: (body: CapabilityDefinition) => void
}

export function Editor({ initial, editing, executable, disabled, onCancel, save }: Props) {
  const [form, setForm] = useState(initial)
  const [http, setHttp] = useState(!executable)
  const [url, setUrl] = useState('')
  const [command, setCommand] = useState('')
  const [args, setArgs] = useState('')
  const [names, setNames] = useState('')
  const [error, setError] = useState('')
  const local = form.kind === 'tool' || (form.kind === 'mcp' && !http)
  const restricted = local && !localConsole()
  function paste(text: string) {
    try {
      const { slug, server } = parsePaste(text)
      if (editing && slug && slug !== form.slug) throw new Error('服务标识与当前编辑项不符')
      setForm({ ...form, slug: editing ? form.slug : slug || form.slug, name: form.name || slug })
      setHttp(server.type === 'http')
      setUrl(server.type === 'http' ? server.url : '')
      setCommand(server.type === 'stdio' ? server.command : '')
      setArgs(server.type === 'stdio' ? server.args.join('\n') : '')
      setNames(Object.keys(server.type === 'stdio' ? server.env : server.headers).join(', '))
      setError('')
    } catch (cause) { setError(cause instanceof Error ? cause.message : '导入失败') }
  }
  function submit(data: FormData) {
    if (restricted) return
    const value = (name: string) => String(data.get(name) ?? '').trim()
    const body = { ...form, name: form.name.trim(), requires: split(value('requires')), executors: split(value('executors')) }
    try {
      if (!body.name) throw new Error('请填写名称')
      const parameters = args ? args.split('\n') : []
      if (body.kind === 'skill') {
        if (!body.content?.trim()) throw new Error('请填写技能正文')
      } else if (body.kind === 'tool') Object.assign(body, commandArgs(command, parameters), { usage: value('usage') })
      else {
        const variables = keys(split(names))
        body.mcp = { [body.slug]: parseServer(http ? { url, headers: variables } : { command, args: parameters, env: variables }) }
      }
      setError('')
      save(body)
    } catch (cause) { setError(cause instanceof Error ? cause.message : '配置有误') }
  }
  return <form className="cap-form" autoComplete="off" aria-busy={disabled || undefined}
    onSubmit={e => { e.preventDefault(); submit(new FormData(e.currentTarget)) }}>
    <fieldset disabled={disabled}>
      {editing && !initial.content && <p className="cap-form__note">当前接口只返回摘要。请重新填写完整定义，保存后替换原内容。</p>}
      {form.kind !== 'skill' && <div className="cap-form__field"><span>接入方式</span><CraftSelect
        ariaLabel="接入方式"
        value={form.kind === 'tool' ? 'tool' : http ? 'http' : 'stdio'}
        options={[
          ...((!editing || form.kind === 'mcp') ? [{ value: 'http', label: 'HTTP MCP' }, { value: 'stdio', label: '本地 stdio MCP' }] : []),
          ...((!editing || form.kind === 'tool') ? [{ value: 'tool', label: '本地 Tool' }] : []),
        ]}
        onChange={next => { setForm({ ...form, kind: next === 'tool' ? 'tool' : 'mcp' }); setHttp(next === 'http'); setNames('') }}
      /></div>}
      {form.kind === 'mcp' && <label>导入配置<input readOnly placeholder="在此粘贴 MCP JSON 自动填充" onPaste={e => { e.preventDefault(); paste(e.clipboardData.getData('text')) }} /></label>}
      <label>名称<input required maxLength={60} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></label>
      <label>标识 slug<input required readOnly={editing} pattern="[a-z][a-z0-9\-]{1,39}" placeholder="小写字母开头，2–40 位" value={form.slug} onChange={e => setForm({ ...form, slug: e.target.value })} /></label>
      <label className="span">摘要<input maxLength={200} value={form.summary} onChange={e => setForm({ ...form, summary: e.target.value })} /></label>
      <label>分类<input maxLength={40} value={form.category} onChange={e => setForm({ ...form, category: e.target.value })} /></label>
      <div className="cap-form__field"><span>权限</span><CraftSelect
        ariaLabel="权限"
        value={form.access_tier}
        options={Object.entries(tiers).map(([tier, name]) => ({ value: tier, label: name }))}
        onChange={next => setForm({ ...form, access_tier: next as Tier })}
      /></div>
      <label>执行器<input name="executors" defaultValue={form.executors.join(', ')} placeholder="多个用逗号分隔" /></label>
      <label>节点要求<input name="requires" defaultValue={form.requires.join(', ')} placeholder="可选，多个用逗号分隔" /></label>
      {form.kind === 'skill' && <label className="span">SKILL.md<textarea rows={8} required value={form.content ?? ''} onChange={e => setForm({ ...form, content: e.target.value })} /></label>}
      {form.kind === 'mcp' && http && <label>HTTPS 地址<input type="url" required value={url} onChange={e => setUrl(e.target.value)} /></label>}
      {local && <><p className="cap-form__note">仅限本机控制台安装，命令由执行节点启动。</p><label>命令<input required value={command} onChange={e => setCommand(e.target.value)} /></label>
        <label>参数，每行一个<textarea rows={2} value={args} onChange={e => setArgs(e.target.value)} /></label></>}
      {form.kind === 'tool' && <label className="span">使用说明<textarea name="usage" maxLength={4000} /></label>}
      {form.kind === 'mcp' && <label>{http ? '请求头变量名' : '环境变量名'}<input placeholder="仅键名，如 API_KEY" value={names} onChange={e => setNames(e.target.value)} /></label>}
      {error && <p role="alert" className="cap-form__error">{error}</p>}
      <footer><button type="button" className="p2p-btn" onClick={onCancel}>取消</button>
        <button type="submit" className="p2p-btn p2p-btn--primary" disabled={restricted}>{editing ? '保存并替换' : '保存'}</button></footer>
    </fieldset>
  </form>
}
