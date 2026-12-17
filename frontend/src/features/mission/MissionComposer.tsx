import { isCloud } from '../../lib/cloud'
/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionComposer.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:927 (data-act="wb-refresh")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useEffect, useRef, useState, type ChangeEvent, type ClipboardEvent, type DragEvent, type FormEvent, type KeyboardEvent } from 'react'
import type { AttachmentDto, MessageReceiptDto, MessageSubmissionDto, SettingsDto, WorkItemDto } from '../../contracts/api'
import { privateCommand, reviewDraft, type DraftRequest } from '../../lib/capabilityDraft'
import { createSubmission, sameSubmission } from '../../lib/submissions'
import { Button, CloseGlyph, ChevronDownGlyph, SearchGlyph } from '../../ui/primitives'
import { SendSlotIcon, sendSlotState } from './DialogueMotionParts'
import { TASK_COMPOSER_PLACEHOLDER } from './composerStatus'
import type { ConsoleDispatch } from '../../registry/types'
import { ComposerContext } from './ComposerContext'
import { ComposerMenu } from './ComposerMenu'

const DISPATCH_RAIL_PLACEHOLDER = '下发指令…'
/** SA-44: Multica comment.leave_comment_placeholder (zh-Hans issues.json) for right-drawer global chat. */
const RIGHT_DRAWER_PLACEHOLDER = '留下评论...'
import { attachmentKey, MAX_COMPOSER_ATTACHMENTS, MAX_COMPOSER_BYTES, validateFile, type ComposerAttachment } from './composerAttachments'
import { composerStatusLine } from './composerStatus'
import { composerEnterIntent } from './keyboardIntent'
import { composerModelView, filterComposerModels, modelMarker, persistModelChoice, selectedModel, shortModelId, type PickerKind } from './composerModels'

export function MissionComposer({
  connected,
  activeTurnId,
  activeTurnStatus = null,
  dispatchedTurnId = null,
  lastTurnStatus = null,
  seedText,
  seedRevision = 0,
  tasks,
  preferences,
  settings,
  dispatch,
  transport,
  initialTarget = null,
  onUpload,
  onSend,
  onTextareaKeyDown,
  compact = false,
  lockTarget = false,
  dispatchRail = false,
  rightDrawer = false,
}: {
  readonly connected: boolean
  readonly activeTurnId: string | null
  readonly activeTurnStatus?: 'pending' | 'processing' | null
  readonly dispatchedTurnId?: string | null
  readonly lastTurnStatus?: { turnId: string; status: MessageReceiptDto['status'] } | null
  readonly seedText: string
  readonly seedRevision?: number
  readonly tasks: readonly WorkItemDto[]
  readonly preferences: Readonly<Record<string, string>>
  readonly settings?: SettingsDto | null
  readonly dispatch?: ConsoleDispatch
  readonly transport: { attachmentPreview: (handle: string) => string; capabilityDraft?: DraftRequest }
  readonly onUpload: (file: Blob, name: string, signal?: AbortSignal) => Promise<AttachmentDto>
  readonly initialTarget?: WorkItemDto | null
  readonly onSend: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  /** Kept for API compatibility with older callers; the picker no longer opens a model workbench. */
  readonly onConfigureModel?: () => void
  readonly onTextareaKeyDown?: (event: KeyboardEvent<HTMLTextAreaElement>) => void
  readonly compact?: boolean
  /** SA-33: task-only composer (side peek footer). The task reference stays pinned to
   * `initialTarget`: no remove button, and it is not cleared after a send. */
  readonly lockTarget?: boolean
  /** SA-44: the right global drawer's composer (IA: no left composer). */
  readonly rightDrawer?: boolean
  /** SA-33 tighten (retargeted SA-44): global dispatch block (ref left-dispatch-only.png):
   * placeholder 「下发指令…」, Super Agent chip, @worker chip, 「派发」 primary button. No + menu. */
  readonly dispatchRail?: boolean
}) {
  const [draft, setDraft] = useState(seedText)
  const [target, setTarget] = useState<WorkItemDto | null>(initialTarget)
  const [attachments, setAttachments] = useState<readonly ComposerAttachment[]>([])
  const [receipt, setReceipt] = useState<MessageReceiptDto | null>(null)
  const [sending, setSending] = useState(false)
  const [failedSubmission, setFailedSubmission] = useState<MessageSubmissionDto | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<AttachmentDto | null>(null)
  const [hint, setHint] = useState<string | null>(null)
  const [history, setHistory] = useState<readonly string[]>([])
  const [histIndex, setHistIndex] = useState(-1)
  const histDraft = useRef('')
  const [picker, setPicker] = useState<PickerKind | null>(null)
  const [modelQuery, setModelQuery] = useState('')
  const [dragActive, setDragActive] = useState(false)
  const dragDepth = useRef(0)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const pickerRef = useRef<HTMLDivElement>(null)
  const mainTriggerRef = useRef<HTMLButtonElement>(null)
  const workerTriggerRef = useRef<HTMLButtonElement>(null)
  const uploadVersions = useRef(new Map<string, object>())
  const uploads = useRef(new Map<string, AbortController>())
  const composing = useRef(false)
  const previewTrigger = useRef<HTMLElement | null>(null)
  const totalBytes = attachments.reduce((sum, item) => sum + item.file.size, 0)
  const uploading = attachments.some((item) => item.state === 'uploading')
  const catalog = composerModelView(settings)
  const mainModel = selectedModel('main', settings, preferences)
  const workerModel = selectedModel('worker', settings, preferences)
  const currentModel = picker === 'main' ? mainModel : workerModel
  const visibleModels = filterComposerModels(catalog.models, modelQuery)
  const togglePicker = (kind: PickerKind) => {
    setPicker((current) => current === kind ? null : kind)
    setModelQuery('')
  }
  const closePicker = () => { setPicker(null); setModelQuery('') }
  // Nested dragenter/dragleave pairs are counted so the dashed frame only clears when the
  // pointer really leaves the host. relatedTarget is ignored: it is unreliable during DnD.
  const onDragEnter = (event: DragEvent) => {
    event.preventDefault()
    if (!event.dataTransfer?.types.includes('Files')) return
    dragDepth.current += 1
    setDragActive(true)
  }
  const onDragLeave = (event: DragEvent) => {
    event.preventDefault()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) setDragActive(false)
  }
  const clearDragOverlay = () => { dragDepth.current = 0; setDragActive(false) }
  // Donor footer popup behaviour: outside press closes; the trigger buttons are excluded so a
  // second press still toggles. Esc is captured at document level so a modal's first Esc only
  // closes the picker. renderToStaticMarkup never runs effects, so SSR stays safe.
  useEffect(() => {
    if (!picker) return
    const onPointerDown = (event: globalThis.PointerEvent) => {
      const target = event.target
      if (!(target instanceof Element)) { closePicker(); return }
      if (pickerRef.current?.contains(target)) return
      if (mainTriggerRef.current?.contains(target) || workerTriggerRef.current?.contains(target)) return
      closePicker()
    }
    const onEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      closePicker()
      const trigger = picker === 'main' ? mainTriggerRef.current : workerTriggerRef.current
      trigger?.focus()
    }
    document.addEventListener('pointerdown', onPointerDown, true)
    document.addEventListener('keydown', onEscape, true)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true)
      document.removeEventListener('keydown', onEscape, true)
    }
  }, [picker])

  useEffect(() => {
    if (!seedRevision) return
    setDraft((current) => current.trim() ? `${current}\n${seedText}` : seedText)
    textareaRef.current?.focus()
  }, [seedRevision, seedText])
  useEffect(() => { setTarget(initialTarget) }, [initialTarget?.id])
  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(compact ? 116 : 180, Math.max(48, el.scrollHeight))}px`
  }, [draft, compact])
  useEffect(() => () => { uploadVersions.current.clear(); uploads.current.forEach((controller) => controller.abort()); uploads.current.clear() }, [])
  useEffect(() => {
    if (!preview) return
    const close = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setPreview(null); previewTrigger.current?.focus() }
    }
    document.addEventListener('keydown', close, true)
    return () => document.removeEventListener('keydown', close, true)
  }, [preview])

  const upload = (item: ComposerAttachment) => {
    const token = {}
    uploadVersions.current.set(item.key, token)
    const controller = new AbortController()
    uploads.current.set(item.key, controller)
    setAttachments((items) => items.map((entry) => entry.key === item.key ? { ...entry, state: 'uploading', error: undefined } : entry))
    void onUpload(item.file, item.file.name, controller.signal).then((uploaded) => {
      if (uploadVersions.current.get(item.key) !== token) return
      setAttachments((items) => items.map((entry) => entry.key === item.key ? { ...entry, state: 'ready', uploaded } : entry))
    }).catch((cause: unknown) => {
      if (controller.signal.aborted || uploadVersions.current.get(item.key) !== token) return
      setAttachments((items) => items.map((entry) => entry.key === item.key ? { ...entry, state: 'failed', error: cause instanceof Error ? cause.message : '上传失败' } : entry))
    }).finally(() => uploads.current.delete(item.key))
  }
  const addFiles = (files: readonly File[]) => {
    setError(null); setHint(null)
    const available = Math.max(0, MAX_COMPOSER_ATTACHMENTS - attachments.length)
    if (files.length > available) { setError('每条消息最多 4 份资料。'); return }
    const incoming = files.map((file) => ({ file, error: validateFile(file) }))
    if (incoming.some((entry) => entry.error) || totalBytes + files.reduce((sum, file) => sum + file.size, 0) > MAX_COMPOSER_BYTES) {
      setError(incoming.find((entry) => entry.error)?.error ?? '附件合计不得超过 8 MiB。')
      return
    }
    const added = incoming.map(({ file }) => ({ key: attachmentKey(file), file, state: 'uploading' as const }))
    setAttachments((items) => [...items, ...added])
    added.forEach(upload)
  }
  const remove = (key: string) => {
    uploads.current.get(key)?.abort()
    uploads.current.delete(key)
    uploadVersions.current.delete(key)
    setAttachments((items) => items.filter((item) => item.key !== key))
  }
  const submit = async () => {
    const clean = draft.trim()
    const ready = attachments.filter((item) => item.state === 'ready' && item.uploaded)
    if ((!clean && !ready.length) || !connected || sending || uploading || attachments.some((item) => item.state === 'failed')) return
    const snapshot = { text: clean, target: target?.id ?? null, handles: ready.map((item) => item.uploaded!.handle), keys: ready.map((item) => item.key) }
    setSending(true)
    setError(null)
    setHint(null)
    if (privateCommand(clean)) {
      try {
        if (snapshot.target || ready.length || !transport.capabilityDraft) throw new Error('请在主对话中单独发送能力声明，不带任务或附件。')
        const result = await reviewDraft(clean, transport.capabilityDraft, (message) => window.confirm(message))
        setHint(result)
        if (!result.startsWith('已取消')) setDraft((current) => current.trim() === clean ? '' : current)
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : '请重新核对私有草稿。')
      } finally {
        setSending(false)
      }
      return
    }
    const candidate = createSubmission(snapshot.text, snapshot.target, snapshot.handles)
    const submission = failedSubmission && sameSubmission(failedSubmission, candidate) ? failedSubmission : candidate
    if (clean) setHistory((items) => [...items, clean])
    setHistIndex(-1)
    histDraft.current = ''
    try {
      const accepted = await onSend(submission)
      setReceipt(accepted)
      setFailedSubmission(null)
      setDraft((current) => current.trim() === snapshot.text ? '' : current)
      setAttachments((items) => items.filter((item) => !snapshot.keys.includes(item.key)))
      if (!lockTarget && snapshot.target === target?.id) setTarget(null)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '发送失败，原提交已保留，可用同一身份重试。')
      setFailedSubmission(submission)
    } finally {
      setSending(false)
    }
  }
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    onTextareaKeyDown?.(event)
    if (event.defaultPrevented || event.nativeEvent.isComposing || composing.current || event.nativeEvent.keyCode === 229) return
    if (event.key === 'Escape') {
      if (histIndex >= 0) {
        event.preventDefault(); event.stopPropagation()
        setDraft(histDraft.current); setHistIndex(-1); setHint(null)
      } else { event.preventDefault(); event.stopPropagation() }
      return
    }
    if ((event.key === 'ArrowUp' || event.key === 'ArrowDown') && !draft && history.length && !event.altKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault()
      if (histIndex < 0) histDraft.current = ''
      const next = event.key === 'ArrowUp' ? Math.min(history.length - 1, histIndex + 1) : Math.max(-1, histIndex - 1)
      setHistIndex(next)
      setDraft(next < 0 ? histDraft.current : history[history.length - 1 - next])
      setHint(next >= 0 ? '↑↓ 翻历史指令 · Esc 还原草稿' : null)
      return
    }
    const touch = typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches
    const intent = composerEnterIntent(event, touch)
    if (intent.prevent) event.preventDefault()
    if (intent.submit) void submit()
  }
  useEffect(() => {
    if (lastTurnStatus) setReceipt((current) => current?.turn_id === lastTurnStatus.turnId ? { ...current, status: lastTurnStatus.status, duplicate: true } : current)
  }, [lastTurnStatus])
  const failed = attachments.some((item) => item.state === 'failed')
  const status = composerStatusLine({ connected, sending, error, hint, hasFailedAttachment: failed, activeTurnId, activeTurnStatus, dispatchedTurnId, receipt })
  const hasDraft = !!(draft.trim() || attachments.some((item) => item.state === 'ready'))
  const ready = connected && hasDraft && !sending && !uploading && !failed
  // M3: one round slot, three Pivot states. No abort-style control; running turns still queue sends.
  const slot = sendSlotState({ sending, hasDraft, activeTurnId, activeTurnStatus })
  const pick = (kind: PickerKind, value: string) => {
    setPicker(null)
    setModelQuery('')
    persistModelChoice(kind, value, dispatch, setError)
  }
  return (
    <div className="mission-composer-dock" data-mission-composer data-slot="composer-shell">
      <form className={`mission-composer ${compact ? 'is-compact' : ''} ${dispatchRail ? 'is-dispatch-rail' : ''} ${rightDrawer ? 'is-right-drawer' : ''} ${lockTarget ? 'is-peek-comment' : ''} ${sending ? 'is-sending' : ''}${dragActive ? ' is-drag-over' : ''}`} data-slot="composer-host" data-composer-drag-over={dragActive ? 'true' : undefined} aria-busy={sending || undefined} onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }} onDragEnter={onDragEnter} onDragOver={(event: DragEvent) => event.preventDefault()} onDragLeave={onDragLeave} onDrop={(event: DragEvent) => { event.preventDefault(); clearDragOverlay(); addFiles(Array.from(event.dataTransfer.files)) }}>
        <ComposerContext target={target} attachments={attachments} previewUrl={transport.attachmentPreview} lockTarget={lockTarget} onRemoveTarget={() => { if (!lockTarget) setTarget(null) }} onRemove={remove} onRetry={upload} onPreview={(item) => { if (item.uploaded) { previewTrigger.current = document.activeElement as HTMLElement; setPreview(item.uploaded) } }} />
        <textarea ref={textareaRef} className="mission-composer__textarea" aria-label="下发任务或提问" rows={1} value={draft} placeholder={connected ? (rightDrawer ? RIGHT_DRAWER_PLACEHOLDER : dispatchRail ? DISPATCH_RAIL_PLACEHOLDER : compact ? TASK_COMPOSER_PLACEHOLDER : '下发指令，@ 引用任务，/ 快捷操作…') : '控制面未连接，暂不可发送'} onChange={(event: ChangeEvent<HTMLTextAreaElement>) => { setDraft(event.target.value); setError(null); setHint(null); setHistIndex(-1) }} onKeyDown={onKeyDown} onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }} onPaste={(event: ClipboardEvent<HTMLTextAreaElement>) => { const files = Array.from(event.clipboardData.files); if (files.length) { event.preventDefault(); addFiles(files) } }} />
        <div className="mission-composer__toolbar">
          <div className="mission-composer__controls">
            {dispatchRail && !rightDrawer ? null : <ComposerMenu tasks={tasks} onAttach={() => fileRef.current?.click()} onTarget={setTarget} />}
            {isCloud() ? <span>Super Agent · 仅问答</span> : <>
            <button ref={mainTriggerRef} type="button" className={`mission-composer__model is-main${picker === 'main' ? ' is-picker-open' : ''}`} aria-expanded={picker === 'main'} onClick={() => togglePicker('main')}>{dispatchRail && !rightDrawer ? <span className="mission-composer__dispatch-label">Super<br />Agent</span> : <>主脑{mainModel ? ` · ${shortModelId(mainModel)}` : ''}</>}<ChevronDownGlyph /></button>
            <button ref={workerTriggerRef} type="button" className={`mission-composer__model is-secondary${picker === 'worker' ? ' is-picker-open' : ''}`} aria-expanded={picker === 'worker'} onClick={() => togglePicker('worker')}>{dispatchRail && !rightDrawer ? '@worker' : <>工作机{workerModel ? ` · ${shortModelId(workerModel)}` : ''}</>}<ChevronDownGlyph /></button>
            </>}
          </div>
          {dispatchRail && !rightDrawer && !isCloud()
            ? <button type="submit" className="mission-composer__submit is-dispatch" aria-label="派发" disabled={!ready}><span>派<br />发</span></button>
            : <button type="submit" className="mission-composer__submit" aria-label="发送" disabled={!ready}><SendSlotIcon state={slot} /></button>}
        </div>
        {picker ? (
          <div ref={pickerRef} className={`mission-composer__picker ${catalog.models.length ? 'has-models' : ''}`} role="menu" aria-label={picker === 'main' ? '选择主脑模型' : '选择工作机模型'}>
            <p className="mission-composer__picker-current">{picker === 'main' ? '当前主脑模型' : '当前工作机模型'}{currentModel ? ` · ${currentModel}` : ' · 未选择'}</p>
            <label className="mission-composer__menu-search mission-composer__picker-search"><span className="mission-composer__search-icon"><SearchGlyph /></span><input aria-label="搜索模型" placeholder="搜索模型…" value={modelQuery} onChange={(event) => setModelQuery(event.target.value)} /></label>
            <div className="mission-composer__picker-list">
              {visibleModels.map((model) => {
                return <button type="button" role="menuitem" key={model.id} className={currentModel === model.id ? 'is-current' : undefined} onClick={() => pick(picker, model.id)}><span className="mission-composer__picker-label">{model.id}</span>{modelMarker(model.id, currentModel)}</button>
              })}
              {!visibleModels.length ? <p>{catalog.notice ?? '没有匹配的模型'}</p> : null}
            </div>
            {catalog.notice && catalog.models.length ? <p className="mission-composer__picker-notice">{catalog.notice}</p> : null}
            {picker === 'main' && catalog.state !== 'verified' && !!dispatch ? <button type="button" role="menuitem" className="mission-composer__picker-refresh" onClick={() => { void dispatch.refreshModels().catch(() => setError('刷新模型目录失败；原模型选择保持不变。')) }}>刷新目录</button> : null}
          </div>
        ) : null}
        <input ref={fileRef} className="mission-composer__file-input" type="file" accept=".png,.jpg,.jpeg,.txt,.md,.markdown,image/png,image/jpeg,text/plain,text/markdown" multiple onChange={(event) => { addFiles(Array.from(event.target.files ?? [])); event.target.value = '' }} />
        {dragActive ? (
          <div className="composer-drop-overlay" data-composer-drop-overlay="true" aria-hidden="false">
            <span className="composer-drop-overlay__pill" role="status">松开以添加文件</span>
          </div>
        ) : null}
      </form>
      {rightDrawer ? null : <p className={`mission-composer__status${error || failed ? ' is-attention' : ''}${hint ? ' is-hint' : ''}`} role={error ? 'alert' : 'status'} title={status}>{status}</p>}
      {preview ? <div className="mission-composer__preview" role="dialog" aria-label="附件预览"><Button aria-label="关闭附件预览" onClick={() => setPreview(null)}><CloseGlyph /></Button>{preview.media_type.startsWith('image/') ? <img src={transport.attachmentPreview(preview.handle)} alt={preview.title} /> : <p>文本附件已上传，可在发送后由主脑读取。</p>}</div> : null}
    </div>
  )
}
