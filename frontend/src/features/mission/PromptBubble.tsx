import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { ChevronDown, Paperclip, Pencil, RotateCcw } from 'lucide-react'
import { getMotionPreference } from '../../lib/appearance'
import type { ChatAttachmentItem } from '../../ui/attachmentPreview'
import { MessageAttachmentGallery } from '../../ui/ChatMedia'
import { CopyButton } from './CopyButton'
import { isPlainEnterSubmit } from './keyboardIntent'

/** Local presentation only: neither attachment names nor coordinates are wire fields. */
export interface PromptPreview {
  titles: readonly string[]
  attachments?: readonly ChatAttachmentItem[]
  arrive?: (bubble: HTMLDivElement | null) => void
}

export function previewPrompt(
  input: HTMLTextAreaElement | null,
  titles: readonly string[],
  attachments?: readonly ChatAttachmentItem[],
): PromptPreview {
  const base: PromptPreview = attachments?.length ? { titles, attachments } : { titles }
  if (!input || !input.animate || getMotionPreference() || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return base
  const origin = input.getBoundingClientRect()
  let fresh = true
  return {
    ...base,
    arrive(bubble) {
      if (!bubble || !fresh) return
      fresh = false
      queueMicrotask(() => {
        if (!bubble.isConnected || bubble.closest('[data-reading-history]')) return
        const end = bubble.getBoundingClientRect()
        const x = Math.max(-14, Math.min(14, (origin.left - end.left) * .12))
        const y = Math.max(-18, Math.min(18, (origin.top - end.bottom) * .3))
        bubble.animate([{ transform: `translate(${x}px,${y}px)`, opacity: .72 }, { transform: 'none', opacity: 1 }],
          { id: 'pivot-prompt-arrival', duration: 180, easing: 'cubic-bezier(.2,.75,.25,1)' })
      })
    },
  }
}

function isLongPrompt(text?: string): boolean {
  if (!text) return false
  return text.length > 360 || text.split('\n').length > 7
}

export function PromptBubble({
  titles,
  attachments,
  arrive,
  id,
  body,
  rawText,
  onReedit,
  onEditSubmit,
  editHint,
  allowAttachmentEdit = false,
  onRetry,
  forceShowActions = false,
  children,
}: Partial<PromptPreview> & {
  id?: string
  body: ReactNode
  rawText?: string
  onReedit?: (text: string) => void
  onEditSubmit?: (nextText: string, keptHandles: readonly string[]) => void | Promise<void>
  editHint?: string
  allowAttachmentEdit?: boolean
  onRetry?: () => void
  forceShowActions?: boolean
  children?: ReactNode
}) {
  const foldable = isLongPrompt(rawText)
  const [folded, setFolded] = useState(foldable)
  const [editing, setEditing] = useState(false)
  const [draftText, setDraftText] = useState(rawText ?? '')
  const [keptAttachments, setKeptAttachments] = useState<readonly ChatAttachmentItem[]>(attachments ?? [])
  const [submitting, setSubmitting] = useState(false)
  const [editError, setEditError] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const composingRef = useRef(false)

  const fitHeight = useCallback(() => {
    const el = inputRef.current
    if (!el || !el.style) return
    el.style.height = 'auto'
    if (el.scrollHeight > 0) el.style.height = `${Math.min(el.scrollHeight, 320)}px`
  }, [])

  useLayoutEffect(() => {
    if (editing) fitHeight()
  }, [editing, draftText, fitHeight])

  useEffect(() => {
    if (!editing) return
    const el = inputRef.current
    if (!el) return
    el.focus?.({ preventScroll: true })
    const len = el.value.length
    el.setSelectionRange?.(len, len)
  }, [editing])

  const startEdit = () => {
    setDraftText(rawText ?? '')
    setKeptAttachments(attachments ?? [])
    setEditError('')
    setEditing(true)
  }

  const cancelEdit = () => {
    if (submitting) return
    setEditing(false)
    setEditError('')
  }

  const canSave = draftText.trim().length > 0 || keptAttachments.length > 0

  const submitEdit = async () => {
    if (!onEditSubmit || submitting || !canSave) return
    setSubmitting(true)
    setEditError('')
    try {
      await onEditSubmit(draftText.trim(), keptAttachments.map(item => item.handle))
      setEditing(false)
    } catch (cause) {
      setEditError(cause instanceof Error ? cause.message : '编辑发送失败，请重试')
    } finally {
      setSubmitting(false)
    }
  }

  const hasAttachments = Boolean(attachments && attachments.length > 0)
  const showEditButton = Boolean(onEditSubmit || (onReedit && rawText !== undefined))
  const showActions = Boolean(rawText?.trim() || onRetry || showEditButton)

  if (editing) {
    return (
      <div className="group relative flex w-full flex-col items-end gap-1" data-editing="true">
        <div className="p2-inline-editor" data-inline-editor="">
          {keptAttachments.length > 0 && (
            <MessageAttachmentGallery
              items={keptAttachments}
              compact
              onRemove={allowAttachmentEdit
                ? (handle) => setKeptAttachments(prev => prev.filter(item => item.handle !== handle))
                : undefined}
            />
          )}
          <textarea
            ref={inputRef}
            rows={2}
            value={draftText}
            disabled={submitting}
            data-inline-edit-input=""
            aria-label="编辑消息"
            placeholder="修改消息内容…"
            className="p2-inline-editor__input scrollbar-sleek"
            onChange={event => {
              setDraftText(event.target.value)
              if (editError) setEditError('')
            }}
            onCompositionStart={() => { composingRef.current = true }}
            onCompositionEnd={() => { composingRef.current = false }}
            onBlur={() => { composingRef.current = false }}
            onKeyDown={event => {
              if (event.key === 'Escape' && !event.nativeEvent.isComposing && !composingRef.current) {
                event.preventDefault()
                event.stopPropagation()
                cancelEdit()
                return
              }
              if (isPlainEnterSubmit({
                key: event.key,
                shiftKey: event.shiftKey,
                repeat: event.repeat,
                isComposing: event.nativeEvent.isComposing,
                composing: composingRef.current,
                keyCode: event.keyCode || event.nativeEvent.keyCode,
              })) {
                event.preventDefault()
                void submitEdit()
              }
            }}
          />
          {editError && <p className="p2-inline-editor__error" role="alert">{editError}</p>}
          <div className="p2-inline-editor__foot">
            <span className="p2-inline-editor__hint">{editHint ?? 'Enter 发送 · Shift+Enter 换行 · Esc 取消'}</span>
            <div className="p2-inline-editor__actions">
              <button
                type="button"
                className="p2-inline-editor__cancel"
                disabled={submitting}
                onClick={cancelEdit}
              >
                取消
              </button>
              <button
                type="button"
                className="p2-inline-editor__submit"
                data-inline-edit-submit=""
                disabled={submitting || !canSave}
                onClick={() => void submitEdit()}
              >
                {submitting ? '发送中…' : '保存并发送'}
              </button>
            </div>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="group relative flex flex-col gap-0.5 items-end">
      <div
        data-chat-bubble=""
        data-folded={foldable && folded ? 'true' : undefined}
        ref={arrive}
        className="min-w-0 max-w-[80%] rounded-xl border border-chat-user-border bg-chat-user-surface px-3.5 py-2.5 text-sm text-chat-foreground-strong select-text"
      >
        <div className="-mx-3.5 px-3.5">
          {hasAttachments
            ? <MessageAttachmentGallery items={attachments!} />
            : titles?.map((title, index) =>
              <div key={index} className="pivot-attached"><Paperclip size={13} />{title}</div>)}
          {rawText === '' && hasAttachments ? null : (
            <div className="native-chat-markdown text-sm" data-native-chat-find-entry={id}>
              {id ? body : <span className="whitespace-pre-wrap">{body}</span>}
            </div>
          )}
        </div>
      </div>
      {children}
      {showActions && (
        <div
          className="orca-user-actions"
          data-user-actions=""
          data-visible={forceShowActions ? 'true' : undefined}
        >
          {onRetry && (
            <button type="button" className="orca-msg-action is-danger" onClick={onRetry}>
              <RotateCcw size={12} aria-hidden />
              <span>重试</span>
            </button>
          )}
          {foldable && (
            <button
              type="button"
              className="orca-msg-action"
              onClick={() => setFolded((prev) => !prev)}
            >
              <ChevronDown size={12} aria-hidden className={folded ? undefined : 'rotate-180'} />
              <span>{folded ? '展开全文' : '收起'}</span>
            </button>
          )}
          {rawText?.trim() && (
            <CopyButton className="orca-msg-action" text={rawText} label="复制提问" copiedLabel="已复制" />
          )}
          {showEditButton && (
            <button
              type="button"
              className="orca-msg-action"
              aria-label={onEditSubmit ? '编辑消息' : '编辑并填入输入框'}
              title={onEditSubmit ? '编辑消息' : '编辑并填入输入框'}
              onClick={() => {
                if (onEditSubmit) startEdit()
                else onReedit?.(rawText ?? '')
              }}
            >
              <Pencil size={12} aria-hidden />
              <span>编辑</span>
            </button>
          )}
        </div>
      )}
    </div>
  )
}
