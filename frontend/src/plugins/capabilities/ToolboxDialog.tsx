import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import type { ToolboxDraft, ToolboxSource } from '../../contracts/toolbox'
import { isCloud, isIntranetHttp } from '../../lib/cloud'
import { TransportError, type KernelTransport } from '../../lib/transport'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { ToolboxBody } from './ToolboxBody'
import { ToolboxFooter } from './ToolboxFooter'
import { checkedDraft, checkedLibrary, checkedPublication, readToolboxFile, requestError, researchTemplate, validateSource } from './toolboxInput'
import './toolbox.css'
import './mobileSkillSheet.css'

const phoneQuery = '(max-width: 767px), (max-width: 900px) and (pointer: coarse)'

function usePhoneCommand(command: boolean) {
  const [phone, setPhone] = useState(() => command && window.matchMedia(phoneQuery).matches)
  useEffect(() => {
    if (!command) return
    const media = window.matchMedia(phoneQuery)
    const sync = () => setPhone(media.matches)
    sync(); media.addEventListener('change', sync); return () => media.removeEventListener('change', sync)
  }, [command])
  return command && phone
}

type Stage = 'edit' | 'preview' | 'library' | 'saved' | 'publish' | 'published'
interface Props {
  api: KernelTransport
  start: 'import' | 'library' | 'command'
  steps?: string
  onClose: () => void
  onPublished?: () => void
}

const labels = {
  preview: '核对私有草稿', library: '私有草稿', saved: '已存入私有草稿',
  publish: '加入工作区前确认', published: '已加入工作区 · 已停用',
}
const recipe = '# 核对资料\n\n1. 明确核对范围；缺少原文时请补充。\n2. 逐项列出依据和差异，区分事实与推断。\n3. 输出结论、尚未核实的部分和下一步建议。\n'
function download(content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a'); link.download = 'SKILL.md'; link.href = url; link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function sourceOf(text: string, command: boolean): ToolboxSource {
  return { kind: !command && text.trimStart().startsWith('{') ? 'mcp' : 'skill', content: text }
}

function cloudRequestError(cause: unknown, writing: boolean) {
  if (cause instanceof TransportError && [401, 403, 404].includes(cause.status)) return '仅受保护的内网主人工作台可以访问私有草稿。当前无权限或服务未开放。'
  return requestError(cause, writing)
}

export default function ToolboxDialog({ api, start, steps: commandText = '', onClose, onPublished }: Props) {
  const command = start === 'command'
  const cloud = isCloud()
  const cloudReadOnly = cloud && !isIntranetHttp()
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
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
      if (command && cause instanceof TransportError && [409, 412].includes(cause.status)) setNeedsIdentity(true)
      setError(local && cause instanceof Error && cause.message ? cause.message
        : cloud ? cloudRequestError(cause, writing) : requestError(cause, writing))
    } finally {
      clearTimeout(timeout)
      if (active.current === controller) { active.current = null; setBusy('') }
    }
  }

  function load() { void run('正在读取私有草稿…', async signal => {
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
    <ToolboxBody
      stage={stage} command={command} sheet={sheet} cloud={cloud} busy={busy} error={error}
      library={library} libraryLoading={libraryLoading} libraryError={libraryError}
      source={source} skill={skill} needsIdentity={needsIdentity} entry={entry} approved={approved}
      file={file} templates={templates} onEdit={edit} onError={setError} onLoad={load}
      onOpenEntry={row => { setEntry(row); go('saved') }} onApprove={value => approve(value)}
      onReadFile={selected => {
        edit(sourceOf('', false))
        void run('正在读取文件…', async () => {
          const next = await readToolboxFile(selected)
          return () => edit(next)
        }, true)
      }}
    />
    <ToolboxFooter stage={stage} sheet={sheet} skill={skill} busy={!!busy} hasContent={!!source.content.trim()} approved={approved} entry={entry} showList={showList}
      onClose={close} onGo={go} onDownload={content => download(content)} onDownloadSource={() => { const checked = validate(); if (checked) download(checked.content) }} onPreview={preview}
      onSave={save} onPublish={publish} />
  </dialog>, document.body)
}
