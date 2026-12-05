/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionComposer.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:927 (data-act="wb-refresh")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useEffect, useRef, useState, type ChangeEvent, type ClipboardEvent, type DragEvent, type FormEvent, type KeyboardEvent } from 'react'
import type { AttachmentDto, MessageReceiptDto, MessageSubmissionDto, WorkItemDto } from '../../contracts/api'
import { createSubmission, sameSubmission } from '../../lib/submissions'
import { Button, CloseGlyph, SendGlyph, ChevronDownGlyph } from '../../ui/primitives'
import type { ConsoleDispatch } from '../../registry/types'
import { ComposerContext } from './ComposerContext'
import { ComposerMenu } from './ComposerMenu'
import { attachmentKey, MAX_COMPOSER_ATTACHMENTS, MAX_COMPOSER_BYTES, validateFile, type ComposerAttachment } from './composerAttachments'

const MAIN_KEY = 'model.main'
const WORKER_KEY = 'model.worker'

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
  dispatch,
  transport,
  initialTarget = null,
  onUpload,
  onSend,
  onConfigureModel,
  onStop,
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
  readonly preferences: Readonly<Record<string, string>>
  readonly dispatch?: ConsoleDispatch
  readonly transport: { attachmentPreview: (handle: string) => string }
  readonly onUpload: (file: Blob, name: string, signal?: AbortSignal) => Promise<AttachmentDto>
  readonly initialTarget?: WorkItemDto | null
  readonly onSend: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  readonly onConfigureModel: () => void
  readonly onStop?: () => void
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
  const [hint, setHint] = useState<string | null>(null)
  const [history, setHistory] = useState<readonly string[]>([])
  const [histIndex, setHistIndex] = useState(-1)
  const histDraft = useRef('')
  const [picker, setPicker] = useState<'main' | 'worker' | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const uploadVersions = useRef(new Map<string, object>())
  const uploads = useRef(new Map<string, AbortController>())
  const composing = useRef(false)
  const previewTrigger = useRef<HTMLElement | null>(null)
  const totalBytes = attachments.reduce((sum, item) => sum + item.file.size, 0)
  const uploading = attachments.some((item) => item.state === 'uploading')
  const models = Object.entries(preferences).filter(([key]) => key.startsWith('model.available.')).map(([key, value]) => ({ key: key.slice('model.available.'.length), value }))
  const mainModel = preferences[MAIN_KEY] ?? ''
  const workerModel = preferences[WORKER_KEY] ?? ''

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
    if (activeTurnId) { setHint('当前回合进行中 · 草稿已保留，停止或等它完成后再发送'); return }
    const snapshot = { text: clean, target: target?.id ?? null, handles: ready.map((item) => item.uploaded!.handle), keys: ready.map((item) => item.key) }
    const candidate = createSubmission(snapshot.text, snapshot.target, snapshot.handles)
    const submission = failedSubmission && sameSubmission(failedSubmission, candidate) ? failedSubmission : candidate
    setSending(true)
    setError(null)
    setHint(null)
    if (clean) setHistory((items) => [...items, clean])
    setHistIndex(-1)
    histDraft.current = ''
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
    const touch = typeof window !== 'undefined' && window.matchMedia('(pointer: coarse)').matches
    if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.metaKey && (!touch || event.ctrlKey || event.metaKey)) {
      event.preventDefault()
      if (event.repeat) return
      if (activeTurnId) { setHint('当前回合进行中 · 草稿已保留，停止或等它完成后再发送'); return }
      void submit()
    }
  }
  useEffect(() => {
    if (lastTurnStatus) setReceipt((current) => current?.turn_id === lastTurnStatus.turnId ? { ...current, status: lastTurnStatus.status, duplicate: true } : current)
  }, [lastTurnStatus])
  const failed = attachments.some((item) => item.state === 'failed')
  const status = sending ? '发送中…' : error ? error : hint ? hint : !connected ? '控制面未连接，暂不可发送' : activeTurnId ? '当前回合进行中' : failed ? '有附件上传失败，点文件名可重试' : dispatchedTurnId && receipt?.turn_id === dispatchedTurnId ? '已派单' : receipt?.status === 'aborted' ? '已停止' : activeTurnStatus === 'processing' && activeTurnId === receipt?.turn_id ? '主脑处理中' : receipt?.status === 'pending' || activeTurnStatus === 'pending' && activeTurnId === receipt?.turn_id ? '服务端已收件 · 排队中' : receipt?.status === 'failed' ? '处理失败' : receipt?.status === 'done' ? '已直答' : ''
  const ready = connected && (draft.trim() || attachments.some((item) => item.state === 'ready')) && !sending && !uploading && !failed
  const pick = (kind: 'main' | 'worker', value: string) => {
    setPicker(null)
    void dispatch?.savePreference(kind === 'main' ? MAIN_KEY : WORKER_KEY, value || null)
  }
  return (
    <div className="mission-composer-dock" data-mission-composer>
      <form className={`mission-composer ${compact ? 'is-compact' : ''}`} onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }} onDragOver={(event: DragEvent) => event.preventDefault()} onDrop={(event: DragEvent) => { event.preventDefault(); addFiles(Array.from(event.dataTransfer.files)) }}>
        <ComposerContext target={target} attachments={attachments} previewUrl={transport.attachmentPreview} onRemoveTarget={() => setTarget(null)} onRemove={remove} onRetry={upload} onPreview={(item) => { if (item.uploaded) { previewTrigger.current = document.activeElement as HTMLElement; setPreview(item.uploaded) } }} />
        <textarea ref={textareaRef} className="mission-composer__textarea" aria-label="下发任务或提问" rows={1} value={draft} placeholder={connected ? '下发指令，可添加资料或 @ 引用任务…' : '控制面未连接，暂不可发送'} onChange={(event: ChangeEvent<HTMLTextAreaElement>) => { setDraft(event.target.value); setError(null); setHint(null); setHistIndex(-1) }} onKeyDown={onKeyDown} onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }} onPaste={(event: ClipboardEvent<HTMLTextAreaElement>) => { const files = Array.from(event.clipboardData.files); if (files.length) { event.preventDefault(); addFiles(files) } }} />
        <div className="mission-composer__toolbar">
          <div className="mission-composer__controls">
            <ComposerMenu tasks={tasks} onAttach={() => fileRef.current?.click()} onTarget={setTarget} />
            <button type="button" className="mission-composer__model" aria-expanded={picker === 'main'} onClick={() => setPicker(picker === 'main' ? null : 'main')}>主脑<ChevronDownGlyph /></button>
            <button type="button" className="mission-composer__model" aria-expanded={picker === 'worker'} onClick={() => setPicker(picker === 'worker' ? null : 'worker')}>工作机<ChevronDownGlyph /></button>
          </div>
          {activeTurnId ? <button type="button" className="mission-composer__stop" onClick={onStop}>停止当前回合</button> : <button type="submit" className="mission-composer__submit" aria-label="发送" disabled={!ready}><SendGlyph /></button>}
        </div>
        {picker ? (
          <div className="mission-composer__picker" role="menu" aria-label={picker === 'main' ? '选择主脑模型' : '选择工作机模型'}>
            {picker === 'main' ? (
              <>
                <button type="button" role="menuitem" onClick={() => { setPicker(null); onConfigureModel() }}>打开主脑模型工作台…</button>
                <button type="button" role="menuitem" onClick={() => pick('main', mainModel)}>当前主脑模型{mainModel ? ` · ${mainModel}` : ' · 未选择'}</button>
              </>
            ) : null}
            {models.map((model) => <button type="button" role="menuitem" key={model.key} onClick={() => pick(picker, model.value)}>{model.value}{(picker === 'main' ? mainModel : workerModel) === model.value ? ' · 已选' : ''}</button>)}
            {!models.length ? <p>暂无可选模型</p> : null}
          </div>
        ) : null}
        <input ref={fileRef} className="mission-composer__file-input" type="file" accept=".png,.jpg,.jpeg,.txt,.md,.markdown,image/png,image/jpeg,text/plain,text/markdown" multiple onChange={(event) => { addFiles(Array.from(event.target.files ?? [])); event.target.value = '' }} />
      </form>
      <p className={`mission-composer__status${error || failed ? ' is-attention' : ''}${hint ? ' is-hint' : ''}`} role={error ? 'alert' : 'status'} title={status}>{status}</p>
      {preview ? <div className="mission-composer__preview" role="dialog" aria-label="附件预览"><Button aria-label="关闭附件预览" onClick={() => setPreview(null)}><CloseGlyph /></Button>{preview.media_type.startsWith('image/') ? <img src={transport.attachmentPreview(preview.handle)} alt={preview.title} /> : <p>文本附件已上传，可在发送后由主脑读取。</p>}</div> : null}
    </div>
  )
}
