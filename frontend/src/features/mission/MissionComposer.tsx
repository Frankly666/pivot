import { useEffect, useState, type FormEvent, type KeyboardEvent } from 'react'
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

  useEffect(() => {
    if (seedText) setDraft(seedText)
  }, [seedText])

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
          className="mission-composer__textarea"
          rows={2}
          value={draft}
          disabled={!connected}
          placeholder={connected ? '输入指令或提问…（Enter 发送，Shift+Enter 换行）' : '控制面未连接'}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
        />
        <div className="mission-composer__toolbar">
          <span className="chip" data-tone={activeTurnId ? 'active' : connected ? 'done' : 'archived'}>
            {!connected ? '控制面未连接' : activeTurnId ? '规划中…' : '已连接'}
          </span>
          <Button tone="primary" type="submit" disabled={!connected || !draft.trim() || sending}>
            <SendGlyph />发送
          </Button>
        </div>
      </form>
    </div>
  )
}
