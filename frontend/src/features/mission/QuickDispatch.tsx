import { lazy, Suspense, useId, useLayoutEffect, useRef, useState } from 'react'
import { ArrowUp, ArrowUpRight, BookOpen, Clock3, Loader2 } from 'lucide-react'
import type { MessageSubmissionDto, TaskPriority } from '../../contracts/api'
import { privateCommand, reviewDraft } from '../../lib/capabilityDraft'
import { createSubmission, sameSubmission } from '../../lib/submissions'
import { PriorityPicker } from './PriorityPicker'
import { KernelTransport } from '../../lib/transport'
import { scheduleCommand } from '../schedules/scheduleText'
import { skillCommand } from '../../plugins/capabilities/skillCommand'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import { isPlainEnterSubmit } from './keyboardIntent'
import './QuickDispatch.css'

const ScheduleDialog = lazy(() => import('../schedules/ScheduleDialog'))
const ToolboxDialog = lazy(() => import('../../plugins/capabilities/ToolboxDialog'))

interface Props {
  connected: boolean
  initialLoading?: boolean
  send: (message: MessageSubmissionDto) => Promise<unknown>
  onSent: () => void
  onExpand?: (trigger: HTMLButtonElement) => void
}

/** This is a new global turn even when a task is open. Never consume the chat draft. */
export function QuickDispatch({ connected, initialLoading, send, onSent, onExpand }: Props) {
  const [draft, setDraft] = useState('')
  const [priority, setPriority] = useState<TaskPriority>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const previous = useRef<MessageSubmissionDto | null>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const command = skillCommand(draft)
  const intent = scheduleCommand(draft)
  const [schedule, openSchedule] = useState<{ text: string; seed: string }>()
  const [workshop, openWorkshop] = useState<{ steps: string; api: KernelTransport }>()
  const disabled = busy || !draft.trim() || (!connected && command === null && intent === null)
  const label = privateCommand(draft.trim()) ? '核对私有草稿' : intent !== null ? '预览定时计划' : command === null ? '发送任务' : '快捷输入沉淀为技能'
  const statusId = useId()
  const statusText = privateCommand(draft.trim()) ? '私有草稿 · 不派发'
    : intent !== null ? priority !== undefined ? '定时 · 保留优先级，不派发' : '定时 · 先核对，不派发'
      : command !== null ? '沉淀技能 · 不派发'
        : !connected ? (initialLoading ? '正在读取…' : '等待重新连接')
          : busy ? '正在发送…' : ''
  const state = busy ? 'busy'
    : !connected ? (initialLoading ? 'loading' : 'offline')
      : privateCommand(draft.trim()) ? 'private'
        : intent !== null ? 'intent'
          : command !== null ? 'command'
            : draft.trim() ? 'ready' : 'empty'
  useLayoutEffect(() => {
    if (!field.current) return
    field.current.style.height = 'auto'
    field.current.style.height = field.current.scrollHeight + 'px'
  }, [draft])
  async function submit() {
    if (disabled || pending.current) return
    // This sidebar bypasses OrcaComposer. Reserve the same exact command here
    // before allocating an outbox ID or changing the priority / retry state.
    if (privateCommand(draft.trim())) {
      pending.current = true
      setBusy(true)
      setError('')
      setNotice('')
      try {
        const result = await reviewDraft(draft.trim(), new KernelTransport().capabilityDraft, message => window.confirm(message))
        setNotice(result)
        if (!result.startsWith('已取消')) setDraft(latest => latest === draft ? '' : latest)
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : '请重新核对私有草稿。')
      } finally {
        pending.current = false
        setBusy(false)
      }
      return
    }
    if (command !== null) {
      openWorkshop({ steps: command, api: new KernelTransport() })
      return
    }
    if (intent !== null) {
      openSchedule({ text: draft, seed: intent })
      return
    }
    pending.current = true
    setBusy(true)
    setError('')
    const message = createSubmission(draft.trim(), null, [], priority)
    if (!previous.current || !sameSubmission(previous.current, message)) previous.current = message
    try {
      await send(previous.current)
      previous.current = null
      setPriority(undefined)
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
    <form className="quick-dispatch" data-state={state} data-has-expand={!!onExpand || undefined} aria-label="快捷派活" aria-busy={busy || undefined} onSubmit={(e) => { e.preventDefault(); void submit() }}>
      <div className="quick-dispatch__field">
        <textarea ref={field} rows={1} value={draft} aria-label="快捷输入" aria-describedby={statusText ? statusId : undefined} placeholder="交给 Super Agent…"
          title="Enter 派发任务 · Shift+Enter 换行"
          onChange={(event) => { setDraft(event.target.value); setError(''); setNotice('') }}
          onKeyDown={(event) => {
            if (!isPlainEnterSubmit({
              key: event.key,
              shiftKey: event.shiftKey,
              repeat: event.repeat,
              isComposing: event.nativeEvent.isComposing,
              keyCode: event.keyCode || event.nativeEvent.keyCode,
            })) return
            event.preventDefault()
            void submit()
          }} />
        {onExpand && <button type="button" className="quick-dispatch__expand" data-full-dispatch
          aria-label="展开完整派活" title="展开完整派活" onClick={event => onExpand(event.currentTarget)}><ArrowUpRight size={16} aria-hidden="true" /></button>}
      </div>
      <div className="quick-dispatch__bar">
        <PriorityPicker automatic label="快捷派活优先级" value={priority} onChange={setPriority} busy={busy} disabled={!connected} />
        {statusText && <span id={statusId} className="quick-dispatch__status" role="status" aria-live="polite">{statusText}</span>}
        <button type="submit" className="quick-dispatch__send" aria-label={label} title={label} disabled={disabled} aria-busy={busy || undefined} data-quick-skill-command={command === null ? undefined : ''}>
          {busy ? <Loader2 className="quick-dispatch__spin" size={16} aria-hidden="true" /> : intent !== null ? <Clock3 size={16} aria-hidden /> : command !== null ? <BookOpen size={16} aria-hidden /> : <ArrowUp size={16} strokeWidth={2.3} aria-hidden="true" />}
        </button>
      </div>
      {notice && <p className="quick-dispatch__notice" role="status">{notice}</p>}
      {error && <p className="quick-dispatch__error" role="alert">{error}</p>}
      {schedule && <Suspense fallback={<SurfacePlaceholder variant="pill" label="正在打开计划…" />}>
        <ScheduleDialog seed={schedule.seed} onClose={saved => {
          openSchedule(undefined)
          if (saved) setDraft(latest => latest === schedule.text ? '' : latest)
          requestAnimationFrame(() => field.current?.focus({ preventScroll: true }))
        }} />
      </Suspense>}
      {workshop && <Suspense fallback={<SurfacePlaceholder variant="pill" label="正在打开工具箱…" />}>
        <ToolboxDialog api={workshop.api} start="command" steps={workshop.steps} onClose={() => {
          openWorkshop(undefined)
          requestAnimationFrame(() => field.current?.focus({ preventScroll: true }))
        }} />
      </Suspense>}
    </form>
  )
}
