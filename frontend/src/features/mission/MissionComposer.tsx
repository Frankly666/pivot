import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Button, SendGlyph } from '../../ui/primitives'

export function MissionComposer({
  connected,
  activeTurnId,
  seedText,
  onSend,
}: {
  readonly connected: boolean
  readonly activeTurnId: string | null
  readonly seedText: string
  readonly onSend: (text: string) => Promise<void>
}) {
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (seedText) {
      setDraft(seedText)
      textareaRef.current?.focus()
    }
  }, [seedText])

  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(148, Math.max(40, el.scrollHeight))}px`
  }, [draft])

  const submit = async () => {
    const clean = draft.trim()
    if (!clean || !connected || sending) return
    setSending(true)
    try {
      setDraft('')
      await onSend(clean)
    } finally {
      setSending(false)
    }
  }

  const onFormSubmit = (e: FormEvent) => {
    e.preventDefault()
    void submit()
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void submit()
    }
  }

  return (
    <div className="mission-composer-dock" data-mission-composer>
      <form className="mission-composer" onSubmit={onFormSubmit}>
        <textarea
          ref={textareaRef}
          className="mission-composer__textarea"
          aria-label="下发任务或提问"
          rows={1}
          value={draft}
          disabled={!connected}
          placeholder={connected ? '下发一个新任务，或直接提问…（Enter 发送，Shift+Enter 换行）' : '控制面未连接，暂不可发送'}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
        />
        <div className="mission-composer__toolbar">
          <div className="mission-composer__controls" aria-live="polite">
            {activeTurnId ? <span className="mission-composer__status">规划中…</span> : null}
          </div>
          <div className="mission-composer__submit-group">
            <Button className={`mission-composer__submit ${connected && draft.trim() && !sending ? 'is-ready' : ''}`} type="submit" aria-label="发送" title={connected ? '发送' : '控制面未连接，暂不可发送'} disabled={!connected || !draft.trim() || sending}>
              <SendGlyph />
            </Button>
          </div>
        </div>
      </form>
    </div>
  )
}
