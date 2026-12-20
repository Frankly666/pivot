import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeft, Check, Download, FileText, LoaderCircle, LockKeyhole, X } from 'lucide-react'
import type { ToolboxDraft, ToolboxSource } from '../../contracts/toolbox'
import { isCloud, isIntranetHttp } from '../../lib/cloud'
import { TransportError, type KernelTransport } from '../../lib/transport'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { PageNotice, PluginState } from '../shared/PluginPage'
import { checkedDraft, checkedLibrary, checkedPublication, checkText, readToolboxFile, requestError, researchTemplate, validateSource } from './toolboxInput'
import './toolbox.css'
import './mobileSkillSheet.css'

const phoneQuery = '(max-width: 767px), (max-width: 900px) and (pointer: coarse)'

/** Resizing must not create another dialog, lose unsaved text or start a preview. */
function usePhoneCommand(command: boolean) {
  const [phone, setPhone] = useState(() => command && window.matchMedia(phoneQuery).matches)
  useEffect(() => {
    if (!command) return
    const media = window.matchMedia(phoneQuery)
    const sync = () => setPhone(media.matches)
    sync()
    media.addEventListener('change', sync)
    return () => media.removeEventListener('change', sync)
  }, [command])
  return command && phone
}

type Stage = 'edit' | 'preview' | 'library' | 'saved' | 'publish' | 'published'
interface Props {
  api: KernelTransport
  start: 'import' | 'library' | 'command'
  /** Only the user's explicit command suffix. No conversation context. */
  steps?: string
  onClose: () => void
  onPublished?: () => void
}

const labels = {
  preview: '核对私有草稿', library: '私有草稿', saved: '已存入私有草稿',
  publish: '加入工作区前确认', published: '已加入工作区 · 已停用',
}
const recipe = '# 核对资料\n\n1. 明确核对范围；缺少原文时请补充。\n2. 逐项列出依据和差异，区分事实与推断。\n3. 输出结论、尚未核实的部分和下一步建议。\n'
const steps = ['标注每条结论对应的来源。', '缺少依据时标记为未核实。', '按结论、风险和待办分段交付。']

function download(content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.download = 'SKILL.md'
  link.href = url
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function sourceOf(text: string, command: boolean): ToolboxSource {
  return { kind: !command && text.trimStart().startsWith('{') ? 'mcp' : 'skill', content: text }
}

function cloudRequestError(cause: unknown, writing: boolean) {
  if (cause instanceof TransportError && [401, 403, 404].includes(cause.status)) {
    return '仅受保护的内网主人工作台可以访问私有草稿。当前无权限或服务未开放。'
  }
  return requestError(cause, writing)
}

export default function ToolboxDialog({ api, start, steps: commandText = '', onClose, onPublished }: Props) {
  const command = start === 'command'
  const cloud = isCloud()
  const cloudReadOnly = cloud && !isIntranetHttp()
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const alert = useRef<HTMLParagraphElement>(null)
  const file = useRef<HTMLInputElement>(null)
  const active = useRef<AbortController | null>(null)
  const [stage, setStage] = useState<Stage>(start === 'library' ? 'library' : 'edit')
  const phone = usePhoneCommand(command)
  const sheet = phone && (stage === 'edit' || stage === 'preview' || stage === 'saved')
  const [seed] = useState(() => {
    try {
      if (commandText) validateSource(sourceOf(commandText, true))
      return { text: commandText, error: '' }
    } catch (cause) { return { text: '', error: (cause as Error).message } }
  })
  const [source, setSource] = useState<ToolboxSource>(() => sourceOf(seed.text, command))
  const [library, setLibrary] = useState<ReturnType<typeof checkedLibrary>>()
  const [entry, setEntry] = useState<ToolboxDraft>()
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(seed.error)
  const [needsIdentity, setNeedsIdentity] = useState(false)
  const [approved, approve] = useState(false)
  const label = stage === 'edit' ? command ? '沉淀为技能' : '导入技能或 MCP' : labels[stage]
  const title = sheet && stage === 'edit' ? '新建 Skill 草稿'
    : sheet && stage === 'preview' ? '预览草稿' : label
  const writing = stage === 'publish' || stage === 'preview'
  const showList = start === 'library'
  const skill = source.kind === 'skill'

  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => {
      active.current?.abort()
      active.current = null
      element.close()
    }
  }, [])
  useLayoutEffect(() => { heading.current?.focus() }, [stage])
  useLayoutEffect(() => { if (error) alert.current?.focus() }, [error])

  function go(next: Stage) {
    setStage(next)
    approve(false)
    setError('')
  }

  function edit(next: ToolboxSource) {
    setSource(next)
    setEntry(undefined)
    go('edit')
  }

  async function run(status: string, work: (signal: AbortSignal) => Promise<() => void>, local = false) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setBusy(status)
    setError('')
    heading.current?.focus()
    const timeout = setTimeout(() => controller.abort('timeout'), 15000)
    try {
      const apply = await work(controller.signal)
      if (!controller.signal.aborted) apply()
      else if (controller.signal.reason === 'timeout') throw new Error()
    } catch (cause) {
      if (active.current !== controller) return
      if (writing) approve(false)
      // Only offer identity overrides in the short flow when a conflict makes them useful.
      if (command && cause instanceof TransportError && [409, 412].includes(cause.status)) setNeedsIdentity(true)
      setError(local && cause instanceof Error && cause.message ? cause.message
        : cloud ? cloudRequestError(cause, writing) : requestError(cause, writing))
    } finally {
      clearTimeout(timeout)
      if (active.current === controller) { active.current = null; setBusy('') }
    }
  }

  function load() {
    void run('正在读取私有草稿…', async signal => {
      const drafts = checkedLibrary(await api.privateDrafts(signal))
      return () => setLibrary(drafts)
    })
  }
  useEffect(() => { if (showList && !cloudReadOnly) load() }, [showList, api, cloudReadOnly])

  if (cloudReadOnly) {
    return createPortal(<dialog ref={dialog} className="tb-dialog p2p-dialog" data-toolbox-dialog="" data-toolbox-readonly=""
      aria-labelledby="tb-dialog-title" onCancel={e => { e.preventDefault(); onClose() }}>
      <header>
        <h2 ref={heading} id="tb-dialog-title" tabIndex={-1}>普通云端会话只读</h2>
        <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon tb-close" aria-label="关闭工具箱"
          onClick={onClose}><X size={16} aria-hidden /></button>
      </header>
      <div className="tb-body">
        <div className="tb-readonly">
          <strong>普通云端会话只读</strong>
          <p>普通云端会话只能查看「目录」与「工作区」，不能导入草稿、发布或管理工作区。请使用受保护的内网主人工作台。</p>
        </div>
      </div>
    </dialog>, document.body)
  }

  function validate() {
    try { return validateSource(source) }
    catch (cause) { setError((cause as Error).message) }
  }

  function preview() {
    const body = validate()
    if (!body) return
    void run('正在核对格式…', async signal => {
      const next = checkedDraft(await api.previewDraft(body, signal), cloud ? { kind: body.kind, content: body.content } : body)
      return () => { setEntry(next); go('preview') }
    })
  }

  function save(row: ToolboxDraft) {
    if (!approved) return
    void run('正在保存私有草稿…', async signal => {
      const saved = checkedDraft(await api.createDraft(source, row.sha256, signal),
        cloud ? { kind: source.kind, content: source.content } : source)
      if (JSON.stringify(saved) !== JSON.stringify(row)) throw new Error()
      return () => { setEntry(saved); go('saved') }
    })
  }

  function publish(row: ToolboxDraft) {
    if (!approved || row.kind !== 'skill') return
    void run('正在加入工作区…', async signal => {
      if (!await checkedPublication(await api.publishSkill(row.slug, row.sha256, signal), row)) throw new Error()
      return () => { go('published'); onPublished?.() }
    })
  }

  function close() { if (!active.current || !writing) onClose() }

  const templates = command && !source.content.trim() && (
    <div className="tb-actions">
      <button type="button" className="p2p-btn" disabled={!!busy} onClick={() => edit(sourceOf(recipe, true))}>套用核对模板</button>
      {!cloud && <button type="button" className="p2p-btn" disabled={!!busy} onClick={() => void run('正在核对当前内置配方…', async signal => {
        let content: string
        try { content = await researchTemplate(await api.capabilities(true, signal)) }
        catch { throw new Error('当前内置研究配方不可用或版本不匹配。可选用核对模板。') }
        return () => edit(sourceOf(content, true))
      }, true)}>复用内置只读研究配方</button>}
    </div>
  )

  const libraryLoading = stage === 'library' && !!busy && !library
  const libraryError = stage === 'library' && !!error && !library

  return createPortal(<dialog ref={dialog} className="tb-dialog p2p-dialog" data-toolbox-dialog="" data-toolbox-stage={stage}
    data-skill-sheet={sheet ? '' : undefined}
    aria-labelledby="tb-dialog-title" aria-busy={!!busy} onCancel={e => { e.preventDefault(); close() }}
    onKeyDown={e => {
      e.stopPropagation()
      if (e.key === 'Escape') {
        e.preventDefault()
        if (!e.nativeEvent.isComposing && (!sheet || e.keyCode !== 229)) close()
      } else keepDialogFocus(e)
    }}>
    <header>
      <h2 ref={heading} id="tb-dialog-title" tabIndex={-1}>{title}</h2>
      <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon tb-close"
        aria-label={sheet ? '关闭草稿' : '关闭工具箱'} disabled={!!busy && writing} onClick={close}><X size={16} aria-hidden /></button>
    </header>
    <div className="tb-body" key={stage}>
      {stage === 'library' && <>
        <p>仅主人可见。草稿不会启用、连接服务或自动加载到任务中。</p>
        {library && library.rejected > 0 && <PageNotice tone="wait" role="status">有 {library.rejected} 份草稿无法核对，未显示。</PageNotice>}
        {libraryLoading && <PluginState compact variant="loading" title={busy} />}
        {libraryError && <PluginState compact variant="error" title="私有草稿读取失败" description={error}
          onRetry={load} retryLabel="重新读取" />}
        {library && !library.rejected && !library.rows.length && <PluginState compact variant="empty"
          title="还没有私有草稿" description="可导入文件，或在任务对话中输入 /skill。" />}
        {library?.rows.map(row => <button type="button" className="p2p-btn tb-row" key={row.kind + '/' + row.slug}
          onClick={() => { setEntry(row); go('saved') }}>
          <span className="tb-row__main">{row.name}<small>{row.kind === 'skill' ? '技能' : 'HTTPS MCP'} · {row.slug}</small></span>
          <span className="tb-row__action">查看</span>
        </button>)}
        {error && library && <PageNotice tone="danger" role="alert"
          action={<button type="button" className="p2p-btn" disabled={!!busy} onClick={load}>重新读取</button>}>
          {error}
        </PageNotice>}
      </>}
      {stage === 'edit' && <>
        {command ? !sheet && <>
          <p>只使用你在指令后填写或在这里选择的步骤。不会发送消息，也不会读取对话、任务记录或附件。</p>
          {templates}
        </> : <>
          <p>单个 UTF-8 文件，最多 16 KiB。也可以直接粘贴正文。请先移除个人信息、公司资料和凭据。</p>
          <input hidden ref={file} type="file" accept=".md,.json" aria-label="选择 SKILL.md 或 MCP JSON" onChange={e => {
            const selected = e.currentTarget.files?.[0]
            e.currentTarget.value = ''
            if (!selected) return
            edit(sourceOf('', false))
            void run('正在读取文件…', async () => {
              const next = await readToolboxFile(selected)
              return () => edit(next)
            }, true)
          }} />
          <div className="tb-actions">
            <button type="button" className="p2p-btn" disabled={!!busy} onClick={() => file.current?.click()}><FileText aria-hidden size={16} />选择文件</button>
            <details><summary>支持的格式</summary>
              <p>SKILL.md：纯 Markdown，可含简单 name、description 头部。不支持代码块、HTML、附件或目录包。</p>
              <p>MCP JSON：mcpServers 内仅一个公开 HTTPS 服务，仅 url 和可选的 type: "http"。不支持命令、环境变量、请求头或查询参数。</p>
              <pre>{'{"mcpServers":{"docs":{"url":"https://docs.example.org/mcp"}}}'}</pre>
            </details>
          </div>
        </>}
        <label>{sheet ? <span className="tb-field-name">技能步骤</span>
          : command ? '可复用步骤 · SKILL.md' : 'SKILL.md 或 MCP JSON'}
          <textarea data-toolbox-source="" disabled={!!busy} rows={sheet ? 3 : 7} spellCheck={false} autoComplete="off"
            placeholder={command ? '写下通用做法，不要包含本次任务的具体数据。' : '选择文件或粘贴正文…'}
            value={source.content} onPaste={e => {
              try { checkText(e.clipboardData.getData('text')) }
              catch (cause) { e.preventDefault(); setError((cause as Error).message) }
            }}
            onChange={e => {
              const value = sourceOf(e.target.value, command)
              edit({ ...source, ...value, slug: value.kind === 'skill' ? source.slug : undefined })
            }} />
        </label>
        {sheet && templates && <details>
          <summary tabIndex={0}>从模板开始</summary>
          {templates}
        </details>}
        {command && !sheet && <div className="tb-actions" aria-label="加入通用步骤">
          {steps.map((step, i) => <button type="button" className="p2p-btn" key={step} disabled={!!busy || source.content.includes(step)}
            onClick={() => edit({ ...source, content: [source.content.trimEnd(), '- ' + step].filter(Boolean).join('\n') })}>
            + {['列依据', '标缺项', '分段交付'][i]}</button>)}
        </div>}
        {(!sheet || needsIdentity || source.name || source.slug) && <details>
          <summary tabIndex={sheet ? 0 : undefined}>{sheet ? '更改名称和标识' : '名称和标识 · 默认自动生成'}</summary>
          <label>名称<input maxLength={60} autoComplete="off" disabled={!!busy} value={source.name ?? ''}
            onChange={e => edit({ ...source, name: e.target.value || undefined })} /></label>
          {skill ? <label>标识<input maxLength={40} autoComplete="off" placeholder="如 brief-check" disabled={!!busy}
            value={source.slug ?? ''} onChange={e => edit({ ...source, slug: e.target.value || undefined })} /></label>
            : <p>服务标识取自 mcpServers 的键名。如需更名，请修改 JSON。</p>}
        </details>}
        {sheet ? <p>预览仅在本机校验，不含对话或附件。请先移除敏感信息。</p>
          : <p>{cloud ? '预览将把上方内容交给受保护的内网主人工作台校验，不保存、不执行。请勿提交敏感内容。'
            : '预览将把上方内容交给本机控制服务校验，不保存、不执行。请勿提交敏感内容。'}</p>}
      </>}
      {stage !== 'edit' && stage !== 'library' && entry && <>
        {!sheet && <div className="tb-meta">
          <strong>{entry.name}</strong><small>{entry.kind === 'skill' ? '只读技能' : 'HTTPS MCP'} · {entry.slug}</small>
          {entry.summary && <p>{entry.summary}</p>}
        </div>}
        {cloud && source.name && source.name !== entry.name && <p>云端以规范化标识「{entry.name}」作为能力名称；正文保持原样。</p>}
        {(!sheet || stage === 'preview') && <pre tabIndex={0} aria-label="完整定义">{entry.content}</pre>}
        {stage === 'preview' && <p>{sheet ? '仅自己可见，不会启用。'
          : '预览有效期为 10 分钟。仅保存到主人的私有草稿，不加入工作区，不会连接服务或启用技能。'}</p>}
        {stage === 'saved' && <p role="status">{sheet ? '在「插件 → 技能与工具 → 私有草稿」查看。'
          : entry.kind === 'skill'
          ? '当前是私有草稿。另行确认后才会在工作区新增技能。'
          : '仅供主人审核的私有配置。未连接服务，不能启用或派给任务。'}</p>}
        {stage === 'publish' && <p>将新增一份整个工作区都能看到的只读技能。保持停用，不自动装配，不更改当前任务，也不覆盖同名技能。</p>}
        {stage === 'published' && <p role="status">{cloud
          ? '工作区技能已新增。要用于后续任务，请在「工具与技能 → 工作区」中明确启用。自动装配仍关闭。'
          : '工作区技能已新增。要用于后续任务，请在「插件 → 技能与工具」中启用。自动装配仍关闭。'}</p>}
        {writing && <label className="tb-check">
          <input type="checkbox" checked={approved} disabled={!!busy} onChange={e => approve(e.target.checked)} />
          {sheet ? '已核对来源和全文，确认无敏感信息' : stage === 'preview'
            ? '已核对来源和完整内容，确认不含敏感信息。' : '同意将此技能共享给整个工作区。'}
        </label>}
      </>}
      {busy && !libraryLoading && <p role="status" className="tb-busy"><LoaderCircle size={16} className="p2p-spin" aria-hidden />{busy}</p>}
      {error && !libraryError && <p role="alert" tabIndex={-1} ref={alert} className="tb-error p2p-notice p2p-notice--danger">{error}</p>}
    </div>
    <footer>
      {stage === 'edit' && <>
        {skill && !sheet && <button type="button" className="p2p-btn" disabled={!!busy || !source.content.trim()} onClick={() => {
          const checked = validate()
          if (checked) download(checked.content)
        }}><Download size={16} aria-hidden />下载 SKILL.md</button>}
        <button type="button" className="p2p-btn p2p-btn--primary tb-primary" data-toolbox-action="preview"
          disabled={!!busy || !source.content.trim()} onClick={preview}>预览草稿</button>
      </>}
      {stage === 'preview' && entry && <>
        <button type="button" className="p2p-btn" disabled={!!busy} onClick={() => go('edit')}>{!sheet && <ArrowLeft size={16} aria-hidden />}修改</button>
        <button type="button" className="p2p-btn p2p-btn--primary tb-primary" data-toolbox-action="save" disabled={!!busy || !approved}
          onClick={() => save(entry)}>{sheet ? '保存为 Skill 草稿'
            : <><LockKeyhole size={16} aria-hidden />保存私有草稿</>}</button>
      </>}
      {stage === 'saved' && sheet && <button type="button" className="p2p-btn p2p-btn--primary tb-primary" onClick={close}>完成</button>}
      {stage === 'saved' && entry && !sheet && <>
        {showList && <button type="button" className="p2p-btn" onClick={() => go('library')}>返回列表</button>}
        {entry.kind === 'skill' && <>
          <button type="button" className="p2p-btn" onClick={() => download(entry.content)}>下载 SKILL.md</button>
          <button type="button" className="p2p-btn" data-toolbox-action="publish" onClick={() => go('publish')}>加入工作区…</button>
        </>}
      </>}
      {stage === 'publish' && entry && <>
        <button type="button" className="p2p-btn" disabled={!!busy} onClick={() => go('saved')}>返回</button>
        <button type="button" className="p2p-btn p2p-btn--primary tb-primary" data-toolbox-action="confirm-publish"
          disabled={!!busy || !approved} onClick={() => publish(entry)}>确认加入 · 保持停用</button>
      </>}
      {stage === 'published' && <button type="button" className="p2p-btn p2p-btn--primary tb-primary" onClick={close}><Check size={16} aria-hidden />完成</button>}
    </footer>
  </dialog>, document.body)
}
