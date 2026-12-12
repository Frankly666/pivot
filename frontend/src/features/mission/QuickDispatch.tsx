import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowUp, Loader2 } from 'lucide-react'
import type { MessageSubmissionDto } from '../../contracts/api'
import { createSubmission, sameSubmission } from '../../lib/submissions'

interface Props {
  connected: boolean
  send: (message: MessageSubmissionDto) => Promise<unknown>
  onSent: () => void
}

/** This is a new global turn even when a task is open. Never consume the chat draft. */
export function QuickDispatch({ connected, send, onSent }: Props) {
  const [draft, setDraft] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const previous = useRef<MessageSubmissionDto | null>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const disabled = !connected || busy || !draft.trim()
  useLayoutEffect(() => {
    if (!field.current) return
    field.current.style.height = 'auto'
    field.current.style.height = field.current.scrollHeight + 'px'
  }, [draft])
  async function submit() {
    if (disabled || pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    const message = createSubmission(draft.trim(), null, [])
    if (!previous.current || !sameSubmission(previous.current, message)) previous.current = message
    try {
      await send(previous.current)
      previous.current = null
      setDraft((latest) => latest === draft ? '' : latest)
      if (field.current?.getClientRects().length) onSent()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '发送失败，请重试')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }
  return (
    <form className="quick-dispatch" aria-label="快捷派活" onSubmit={(e) => { e.preventDefault(); void submit() }}>
      <textarea ref={field} rows={1} value={draft} aria-label="快捷输入" placeholder="交给 Super Agent…"
        onChange={(event) => { setDraft(event.target.value); setError('') }}
        onKeyDown={(event) => {
          if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return
          event.preventDefault()
          void submit()
        }} />
      <div className="quick-dispatch__bar">
        <span role="status">{!connected ? '等待重新连接' : busy ? '正在发送…' : '回车派发任务'}</span>
        <button type="submit" aria-label="发送任务" title="发送任务" disabled={disabled}>
          {busy ? <Loader2 size={15} /> : <ArrowUp size={16} strokeWidth={2.3} />}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  )
}
