import { useState, type ReactNode } from 'react'
import { ChevronDown, Paperclip, Pencil } from 'lucide-react'
import { getMotionPreference } from '../../lib/appearance'
import { CopyButton } from './CopyButton'

/** Local presentation only: neither attachment names nor coordinates are wire fields. */
export interface PromptPreview {
  titles: readonly string[]
  arrive?: (bubble: HTMLDivElement | null) => void
}

export function previewPrompt(input: HTMLTextAreaElement | null, titles: readonly string[]): PromptPreview {
  if (!input || !input.animate || getMotionPreference() || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return { titles }
  const origin = input.getBoundingClientRect()
  let fresh = true
  return { titles, arrive(bubble) {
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
  } }
}

function isLongPrompt(text?: string): boolean {
  if (!text) return false
  return text.length > 360 || text.split('\n').length > 7
}

export function PromptBubble({ titles, arrive, id, body, rawText, onReedit, children }: Partial<PromptPreview> & {
  id?: string
  body: ReactNode
  rawText?: string
  onReedit?: (text: string) => void
  children?: ReactNode
}) {
  const foldable = isLongPrompt(rawText)
  const [folded, setFolded] = useState(foldable)
  const showActions = Boolean(rawText?.trim())
  return (
    <div className="group relative flex flex-col gap-0.5 items-end">
      <div
        data-chat-bubble=""
        data-folded={foldable && folded ? 'true' : undefined}
        ref={arrive}
        className="min-w-0 max-w-[80%] rounded-xl border border-chat-user-border bg-chat-user-surface px-3.5 py-2.5 text-sm text-chat-foreground-strong select-text"
      >
        <div className="-mx-3.5 px-3.5">
          {titles?.map((title, index) =>
            <div key={index} className="pivot-attached"><Paperclip size={13} />{title}</div>)}
          <div className="native-chat-markdown text-sm" data-native-chat-find-entry={id}>
            {id ? body : <span className="whitespace-pre-wrap">{body}</span>}
          </div>
        </div>
      </div>
      {showActions && (
        <div className="orca-user-actions" data-user-actions="">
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
          <CopyButton className="orca-msg-action" text={rawText!} label="复制提问" copiedLabel="已复制" />
          {onReedit && (
            <button
              type="button"
              className="orca-msg-action"
              aria-label="编辑并填入输入框"
              title="编辑并填入输入框"
              onClick={() => onReedit(rawText!)}
            >
              <Pencil size={12} aria-hidden />
              <span>编辑</span>
            </button>
          )}
        </div>
      )}
      {children}
    </div>
  )
}
