import { useId, useRef, useState, type FormEvent } from 'react'
import type { MarketplaceKind, MarketplacePublishReq, MarketplaceSource } from '../../contracts/marketplace'
import type { KernelTransport } from '../../lib/transport'
import { MarketplaceDialog } from './MarketplaceModals'
import { pushStatusToast } from '../../ui/CraftToast'
import { checkText } from './toolboxInput'
import { readUploadFile, uploadDefinition, uploadMetadata, uploadUrl, type UploadMetadata } from './uploadDefinition'

interface ModalProps {
  api: KernelTransport
  sources: readonly MarketplaceSource[]
  onClose: () => void
  onChanged: () => void
}
type Item = { kind: MarketplaceKind; slug: string; name: string; summary?: string; origin?: 'installed' | 'workspace' | 'user_home' }
type Mode = 'file' | 'paste' | 'url'
const modes: ReadonlyArray<[Mode, string]> = [['file', '上传本地文件'], ['paste', '直接粘贴/编写'], ['url', 'HTTPS URL']]
const kinds = { skill: 'Skill', mcp: 'MCP', plugin: '插件' }
const formats = { skill: 'SKILL.md', mcp: 'mcpServers JSON', plugin: 'plugin.yaml' }

function SourcePicker({ sources, value, onChange, disabled }: Pick<ModalProps, 'sources'> & {
  value: string; onChange: (id: string) => void; disabled: boolean
}) {
  return <label className="mp-stack">发布到商城源
    <select className="mp-input" aria-label="发布到商城源" value={value} required disabled={disabled || !sources.length}
      onChange={event => onChange(event.target.value)}>
      {!sources.some(source => source.id === value) && <option value="">请选择可发布的商城源</option>}
      {sources.map(source => <option key={source.id} value={source.id}>{source.name}</option>)}
    </select>
  </label>
}

async function publish(api: KernelTransport, request: MarketplacePublishReq) {
  // Whitelist the public metadata. Source tokens are managed by the server.
  for (const field of [request.slug, request.name, request.version, request.summary]) if (field) checkText(field)
  const result = await api.publishToMarketplace(request)
  if (!result.ok) throw new Error('商城源未确认上架，请检查发布权限后重试。')
  pushStatusToast('已上架「' + request.name + '」')
}

function failure(cause: unknown) {
  return cause instanceof Error && cause.message ? cause.message : '请求失败，请重试。'
}

export function PublishExistingModal({ api, sources, onClose, onChanged, item }: ModalProps & { item: Item }) {
  const formId = useId()
  const [picked, setPicked] = useState<string>()
  const sourceId = picked ?? sources[0]?.id ?? ''
  const available = sources.some(source => source.id === sourceId)
  const [version, setVersion] = useState('')
  const [summary, setSummary] = useState(item.summary ?? '')
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (pending.current || !available) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      await publish(api, { source_id: sourceId, kind: item.kind, slug: item.slug, name: item.name,
        ...(item.origin && { origin: item.origin }),
        ...(version.trim() && { version: version.trim() }), ...(summary.trim() && { summary: summary.trim() }) })
    } catch (cause) { setError(failure(cause)); return }
    finally { pending.current = false; setBusy(false) }
    onChanged()
    onClose()
  }

  return <MarketplaceDialog title={'上架到商城 · ' + item.name} busy={busy} onClose={onClose}>
    <form id={formId} className="mp-dialog__body" onSubmit={submit}>
      <span>{kinds[item.kind]} · {item.slug}</span>
      <SourcePicker sources={sources} value={available ? sourceId : ''} onChange={setPicked} disabled={busy} />
      {!sources.length && <p>请先在「商城源」订阅目录并配置发布令牌。</p>}
      <label className="mp-stack">版本（可选）<input className="mp-input" value={version} disabled={busy}
        placeholder="沿用当前版本" onChange={event => setVersion(event.target.value)} /></label>
      <label className="mp-stack">摘要（可选）<textarea className="mp-input" rows={2} value={summary} disabled={busy}
        onChange={event => setSummary(event.target.value)} /></label>
    </form>
    <footer className="mp-dialog__foot">
      {error && <p role="alert" className="mp-error">{error}</p>}
      <button type="button" className="p2p-btn" disabled={busy} onClick={onClose}>取消</button>
      <button type="submit" form={formId} className="p2p-btn p2p-btn--primary" disabled={busy || !available}>
        {busy ? '正在上架…' : '确认上架'}
      </button>
    </footer>
  </MarketplaceDialog>
}

export function CapabilityUploadPublishModal({ api, kind, sources, onClose, onChanged, onOpenDailyConfig }: ModalProps & {
  kind: MarketplaceKind; onOpenDailyConfig?: (seed?: string) => void
}) {
  const formId = useId()
  const [mode, setMode] = useState<Mode>('file')
  const [fileText, setFileText] = useState('')
  const [pasteText, setPasteText] = useState('')
  const [filename, setFilename] = useState('')
  const [url, setUrl] = useState('')
  const [edits, setEdits] = useState<{ file?: Partial<UploadMetadata>; paste?: Partial<UploadMetadata> }>({})
  const textMode = mode === 'file' ? 'file' : 'paste'
  const content = textMode === 'file' ? fileText : pasteText
  const fields = { ...uploadMetadata(kind, content), ...edits[textMode] }
  const [install, setInstall] = useState(true)
  const [listing, setListing] = useState(false)
  const [picked, setPicked] = useState<string>()
  const sourceId = picked ?? sources[0]?.id ?? ''
  const available = sources.some(source => source.id === sourceId)
  const [installed, setInstalled] = useState<Item>()
  const [unconfirmed, setUnconfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const [error, setError] = useState('')
  const locked = busy || !!installed || unconfirmed
  const hasInput = mode === 'url' ? !!url.trim() : !!content.trim()
  const canSubmit = !unconfirmed && hasInput && (install || listing) && (!listing || available)
  const action = installed ? '重试上架' : listing ? (install ? '安装并上架' : '确认上架') : '安装到本机'

  async function read(file?: File) {
    if (pending.current || !file) return
    pending.current = true
    setBusy(true)
    setFileText('')
    setEdits(previous => ({ ...previous, file: undefined }))
    setError('')
    setFilename('')
    try {
      setFileText(await readUploadFile(kind, file))
      setFilename(file.name)
    } catch (cause) { setError(failure(cause)) }
    finally { pending.current = false; setBusy(false) }
  }

  function switchMode(next: Mode) {
    setMode(next)
    setError('')
    if (next === 'url') setInstall(true)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (pending.current || !canSubmit) return
    pending.current = true
    setBusy(true)
    setError('')
    let changed = false
    try {
      const definition = !installed && mode !== 'url' ? uploadDefinition(kind, content, fields, install) : undefined
      let item: Item = installed ?? { kind, ...fields }
      if (install && !installed) {
        const result = await api.installMarketplaceItem(mode === 'url'
          ? { url: uploadUrl(url), expected_kind: kind, auto_enable: true }
          : { definition, expected_kind: kind, auto_enable: true })
        changed = true
        const capability = result?.capability
        const resultKind = capability?.kind
        if (!capability?.slug || (resultKind !== 'plugin' && resultKind !== 'mcp' && resultKind !== 'skill')) {
          setUnconfirmed(true)
          throw new Error('安装请求已提交，但未收到完整的条目标识。请关闭弹窗，在已安装列表中核对。')
        }
        item = { kind: resultKind, slug: capability.slug, name: capability.name || capability.slug, summary: capability.summary }
        if (resultKind !== kind) {
          setUnconfirmed(true)
          throw new Error('已安装的类型为' + kinds[item.kind] + '，请关闭弹窗并在对应标签页核对。')
        }
        setInstalled(item)
        if (!listing) pushStatusToast('已安装「' + item.name + '」')
      }
      if (listing) {
        await publish(api, { source_id: sourceId, ...item, ...(!install && definition ? { definition } : {}) })
        changed = true
      }
    } catch (cause) { setError(failure(cause)); return }
    finally {
      pending.current = false
      setBusy(false)
      if (changed) onChanged()
    }
    onClose()
  }

  return <MarketplaceDialog title={'添加 / 上传 ' + kinds[kind]} onClose={onClose} busy={busy}>
    <form id={formId} className="mp-dialog__body" onSubmit={submit}>
      <div className="mp-seg" role="group" aria-label="输入方式">{modes.map(([key, label]) =>
        <button key={key} type="button" disabled={locked} aria-pressed={mode === key} onClick={() => switchMode(key)}>{label}</button>)}
      </div>
      {mode === 'file' && <label className="mp-stack">{formats[kind]} 文件
        <input type="file" accept=".md,.json,.yaml,.yml" className="mp-input" disabled={locked}
          onChange={event => { void read(event.target.files?.[0]); event.target.value = '' }} />
        {filename && <span>{filename}</span>}
      </label>}
      {mode === 'paste' && <label className="mp-stack">{formats[kind]} 内容
        <textarea className="mp-input" rows={6} required value={content} disabled={locked}
          onChange={event => { setPasteText(event.target.value); setError('') }} />
      </label>}
      {mode === 'url' ? <label className="mp-stack">HTTPS URL
        <input className="mp-input" type="url" required value={url} disabled={locked} onChange={event => setUrl(event.target.value)} />
        <span>从链接安装后，可将实际安装的条目上架。</span>
      </label> : <div className="mp-source-form">
        {([['slug', '标识 slug'], ['name', '名称'], ['summary', '摘要']] as const).map(([key, label]) =>
          <label key={key} className="mp-stack">{label}
            <input className="mp-input" required={key !== 'summary'} value={fields[key]} disabled={locked}
              onChange={event => setEdits({ ...edits, [textMode]: { ...edits[textMode], [key]: event.target.value } })} />
          </label>)}
      </div>}
      <label><input type="checkbox" checked={install} disabled={locked || mode === 'url'}
        onChange={event => setInstall(event.target.checked)} />安装到本机</label>
      <label><input type="checkbox" checked={listing} disabled={locked || (!listing && !sources.length)}
        onChange={event => setListing(event.target.checked)} />同时上架到独立商城</label>
      {listing && <SourcePicker sources={sources} value={available ? sourceId : ''} onChange={setPicked} disabled={busy} />}
      {!sources.length && <p>如需上架，请先在「商城源」订阅目录并配置发布令牌。</p>}
    </form>
    <footer className="mp-dialog__foot">
      {installed && <p role="status">「{installed.name}」已安装到本机。</p>}
      {error && <p role="alert" className="mp-error">{error}</p>}
      {onOpenDailyConfig && !installed && <button type="button" className="p2p-btn" disabled={busy}
        onClick={() => { onClose(); onOpenDailyConfig('请帮我' + (kind === 'skill' ? '编写 Skill。' : '配置并安装' + kinds[kind] + '。')) }}>
        {kind === 'skill' ? '在对话中编写' : kind === 'mcp' ? '在对话中配置' : '在对话中安装'}
      </button>}
      <button type="button" className="p2p-btn" disabled={busy} onClick={onClose}>{installed || unconfirmed ? '关闭' : '取消'}</button>
      <button type="submit" form={formId} className="p2p-btn p2p-btn--primary" disabled={busy || !canSubmit}>
        {busy ? '处理中…' : action}
      </button>
    </footer>
  </MarketplaceDialog>
}
