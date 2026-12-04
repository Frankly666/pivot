import { useEffect, useRef, useState, type ChangeEvent, type ClipboardEvent, type DragEvent, type FormEvent, type KeyboardEvent } from 'react'
import type { AttachmentDto, MessageReceiptDto, MessageSubmissionDto, SettingsDto, WorkItemDto } from '../../contracts/api'
import { createSubmission, sameSubmission } from '../../lib/submissions'
import { Button, CloseGlyph, SendGlyph, ChevronDownGlyph } from '../../ui/primitives'
import { ComposerContext } from './ComposerContext'
import { ComposerMenu } from './ComposerMenu'
import { attachmentKey, MAX_COMPOSER_ATTACHMENTS, MAX_COMPOSER_BYTES, validateFile, type ComposerAttachment } from './composerAttachments'

export function MissionComposer({
  connected,
  activeTurnId,
  activeTurnStatus = null,
  dispatchedTurnId = null,
  lastTurnStatus = null,
  seedText,
  seedRevision = 0,
  tasks,
  settings,
  transport,
  initialTarget = null,
  onUpload,
  onSend,
  onStop,
  onConfigureModel,
  onTextareaKeyDown,
  compact = false,
}: {
  readonly connected: boolean
  readonly activeTurnId: string | null
  readonly activeTurnStatus?: 'pending' | 'processing' | null
  readonly dispatchedTurnId?: string | null
  readonly lastTurnStatus?: { turnId: string; status: MessageReceiptDto['status'] } | null
  readonly seedText: string
  readonly seedRevision?: number
  readonly tasks: readonly WorkItemDto[]
  readonly settings: SettingsDto | null
  readonly transport: { attachmentPreview: (handle: string) => string }
  readonly onUpload: (file: Blob, name: string, signal?: AbortSignal) => Promise<AttachmentDto>
  readonly initialTarget?: WorkItemDto | null
  readonly onSend: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  readonly onStop: (turnId: string) => Promise<{ turn_id: string; status: MessageReceiptDto['status']; aborted: boolean } | void>
  readonly onConfigureModel: () => void
  readonly onTextareaKeyDown?: (event: KeyboardEvent<HTMLTextAreaElement>) => void
  readonly compact?: boolean
}) {
  const [draft, setDraft] = useState(seedText)
  const [target, setTarget] = useState<WorkItemDto | null>(initialTarget)
  const [attachments, setAttachments] = useState<readonly ComposerAttachment[]>([])
  const [receipt, setReceipt] = useState<MessageReceiptDto | null>(null)
  const [sending, setSending] = useState(false)
  const [failedSubmission, setFailedSubmission] = useState<MessageSubmissionDto | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<AttachmentDto | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const uploadVersions = useRef(new Map<string, object>())
  const uploads = useRef(new Map<string, AbortController>())
  const composing = useRef(false)
  const previewTrigger = useRef<HTMLElement | null>(null)
  const totalBytes = attachments.reduce((sum, item) => sum + item.file.size, 0)
  const uploading = attachments.some((item) => item.state === 'uploading')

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
    el.style.height = `${Math.min(compact ? 116 : 180, Math.max(compact ? 48 : 48, el.scrollHeight))}px`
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
    setError(null)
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
    const candidate = createSubmission(snapshot.text, snapshot.target, snapshot.handles)
    const submission = failedSubmission && sameSubmission(failedSubmission, candidate) ? failedSubmission : candidate
    setSending(true)
    setError(null)
    try {
      const accepted = await onSend(submission)
      setReceipt(accepted)
      setFailedSubmission(null)
      setDraft((current) => current.trim() === snapshot.text ? '' : current)
      setAttachments((items) => items.filter((item) => !snapshot.keys.includes(item.key)))
      if (snapshot.target === target?.id) setTarget(null)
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
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); return }
    const touch = typeof window !== 'undefined' && window.matchMedia('(pointer: coarse)').matches
    if (event.key === 'Enter' && !event.shiftKey && (!touch || event.ctrlKey || event.metaKey)) {
      event.preventDefault()
      if (!event.repeat) void submit()
    }
  }
  const stop = async (turnId: string) => {
    try {
      const stopped = await onStop(turnId)
      if (stopped?.aborted) setReceipt((current) => current?.turn_id === turnId ? { ...current, status: stopped.status, duplicate: true } : current)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '停止失败')
    }
  }
  useEffect(() => {
    if (lastTurnStatus) setReceipt((current) => current?.turn_id === lastTurnStatus.turnId ? { ...current, status: lastTurnStatus.status, duplicate: true } : current)
  }, [lastTurnStatus])
  const status = sending ? '发送中…' : error ? error : dispatchedTurnId && receipt?.turn_id === dispatchedTurnId ? '已派单 · 可查看任务卡' : receipt?.status === 'aborted' ? '已停止' : activeTurnStatus === 'processing' && activeTurnId === receipt?.turn_id ? '主脑处理中' : receipt?.status === 'pending' || activeTurnStatus === 'pending' && activeTurnId === receipt?.turn_id ? '服务端已收件 · 排队中' : receipt?.status === 'failed' ? '处理失败 · 可重新发送' : receipt?.status === 'done' ? '已完成' : '未发送'
  return (
    <div className="mission-composer-dock" data-mission-composer>
      <form className={`mission-composer ${compact ? 'is-compact' : ''}`} onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }} onDragOver={(event: DragEvent) => event.preventDefault()} onDrop={(event: DragEvent) => { event.preventDefault(); addFiles(Array.from(event.dataTransfer.files)) }}>
        <ComposerContext target={target} attachments={attachments} previewUrl={transport.attachmentPreview} onRemoveTarget={() => setTarget(null)} onRemove={remove} onRetry={upload} onPreview={(item) => { if (item.uploaded) { previewTrigger.current = document.activeElement as HTMLElement; setPreview(item.uploaded) } }} />
        <textarea ref={textareaRef} className="mission-composer__textarea" aria-label="下发任务或提问" rows={1} value={draft} disabled={!connected} placeholder={connected ? '下发指令，可添加资料或 @ 引用任务…' : '控制面未连接，暂不可发送'} onChange={(event: ChangeEvent<HTMLTextAreaElement>) => setDraft(event.target.value)} onKeyDown={onKeyDown} onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }} onPaste={(event: ClipboardEvent<HTMLTextAreaElement>) => { const files = Array.from(event.clipboardData.files); if (files.length) { event.preventDefault(); addFiles(files) } }} />
        <div className="mission-composer__toolbar">
          <div className="mission-composer__controls"><ComposerMenu tasks={tasks} onAttach={() => fileRef.current?.click()} onTarget={setTarget} /><button type="button" className="mission-composer__model" onClick={onConfigureModel} aria-label="打开 Pivot2 模型工作台" title={settings?.model_catalog?.message ? `${settings.model_catalog.message} · 点击打开 Pivot2 模型工作台刷新并选模` : '打开 Pivot2 模型工作台刷新并保存主脑模型'}><span className="mission-composer__model-name">{settings?.model ?? '配置主脑模型'}</span><ChevronDownGlyph /></button><span className="mission-composer__status" role={error ? 'alert' : 'status'} title={error ?? undefined}>{status}</span></div>
          <div className="mission-composer__submit-group">{activeTurnId ? <Button className="mission-composer__stop" aria-label="停止当前回合" onClick={() => { void stop(activeTurnId) }}>停止</Button> : <Button className={`mission-composer__submit ${connected && (draft.trim() || attachments.length) && !sending ? 'is-ready' : ''}`} type="submit" aria-label="发送" disabled={!connected || sending || uploading || (!draft.trim() && !attachments.some((item) => item.state === 'ready')) || attachments.some((item) => item.state === 'failed')}><SendGlyph /></Button>}</div>
        </div>
        <input ref={fileRef} className="mission-composer__file-input" type="file" accept=".png,.jpg,.jpeg,.txt,.md,.markdown,image/png,image/jpeg,text/plain,text/markdown" multiple onChange={(event) => { addFiles(Array.from(event.target.files ?? [])); event.target.value = '' }} />
      </form>
      {preview ? <div className="mission-composer__preview" role="dialog" aria-label="附件预览"><Button aria-label="关闭附件预览" onClick={() => setPreview(null)}><CloseGlyph /></Button>{preview.media_type.startsWith('image/') ? <img src={transport.attachmentPreview(preview.handle)} alt={preview.title} /> : <p>文本附件已上传，可在发送后由主脑读取。</p>}</div> : null}
    </div>
  )
}
