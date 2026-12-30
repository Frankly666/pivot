import { lazy, memo, Suspense, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { ArrowUp, ArrowUpRight, BookOpen, Clock3, Loader2 } from 'lucide-react'
import type { MessageSubmissionDto, TaskPriority } from '../../contracts/api'
import { privateCommand, reviewDraft } from '../../lib/capabilityDraft'
import { createSubmission, sameSubmission } from '../../lib/submissions'
import { PriorityPicker } from './PriorityPicker'
import type { KernelTransport } from '../../lib/transport'
import { getSharedTransport } from '../../entities/conversation/conversationTransport'
import { scheduleCommand } from '../schedules/scheduleText'
import { skillCommand } from '../../plugins/capabilities/skillCommand'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import { isPlainEnterSubmit } from './keyboardIntent'
import { readSharedGlobalDraft, subscribeSharedGlobalDraft, writeSharedGlobalDraft } from './globalDispatch'
import './QuickDispatch.css'

const ScheduleDialog = lazy(() => import('../schedules/ScheduleDialog'))
const ToolboxDialog = lazy(() => import('../../plugins/capabilities/ToolboxDialog'))

interface Props {
  readonly compact?: boolean
  connected: boolean
  initialLoading?: boolean
  working?: boolean
  syncGlobalDraft?: boolean
  send: (message: MessageSubmissionDto) => Promise<unknown>
  onSent: () => void
  onExpand?: (trigger: HTMLButtonElement) => void
}

/** This is a new global turn even when a task is open. Coaxially syncs draft with the Centered Stage when enabled. */
export const QuickDispatch = memo(function QuickDispatch({ compact = false, connected, initialLoading, working = false, syncGlobalDraft = false, send, onSent, onExpand }: Props) {
  const [draft, setDraftState] = useState(() => (syncGlobalDraft ? readSharedGlobalDraft() : ''))
  const [priority, setPriority] = useState<TaskPriority>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const previous = useRef<MessageSubmissionDto | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const setDraft = (next: string | ((prev: string) => string)) => {
    setDraftState((prev) => {
      const resolved = typeof next === 'function' ? next(prev) : next
      if (syncGlobalDraft) writeSharedGlobalDraft(resolved)
      return resolved
    })
  }
  useEffect(() => {
    if (!syncGlobalDraft) return
    return subscribeSharedGlobalDraft((shared) => {
      setDraftState((prev) => (prev === shared ? prev : shared))
    })
  }, [syncGlobalDraft])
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
        const result = await reviewDraft(draft.trim(), getSharedTransport().capabilityDraft, message => window.confirm(message))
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
      openWorkshop({ steps: command, api: getSharedTransport() })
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
  if (compact) {
    const dormantLabel = draft.trim()
      ? draft.trim()
      : working
        ? 'Super Agent 处理中…'
        : !connected
          ? (initialLoading ? '正在连接…' : '等待重新连接')
          : '交给 Super Agent…'
    return (
      <div
        className="quick-dispatch quick-dispatch--dormant"
        data-state={state}
        data-working={working ? 'true' : undefined}
        data-has-expand={!!onExpand || undefined}
      >
        <button
          type="button"
          className="quick-dispatch__brand-trigger quick-dispatch__dormant-btn"
          data-full-dispatch
          aria-label={working ? 'Super Agent 正在后台处理，点击展开全局对话' : '唤醒 Super Agent 居中对话'}
          title="唤醒 Super Agent 全局对话 (⌘J)"
          onClick={(event) => onExpand?.(event.currentTarget)}
        >
          <span className="quick-dispatch__dormant-mark" aria-hidden="true">
            <SuperAgentMark size={14} strokeWidth={2.2} className={working ? 'quick-dispatch__pulse-mark' : undefined} />
          </span>
          <span className="quick-dispatch__dormant-label">{dormantLabel}</span>
          <kbd className="quick-dispatch__kbd" aria-hidden="true">⌘J</kbd>
        </button>
      </div>
    )
  }
  return (
    <form ref={formRef} className="quick-dispatch" data-state={state} data-working={working ? 'true' : undefined} data-has-expand={!!onExpand || undefined} aria-label="快捷派活" aria-busy={busy || undefined} onSubmit={(e) => { e.preventDefault(); void submit() }}>
      {working && onExpand && !draft.trim() && (
        <button type="button" className="quick-dispatch__live-pill" onClick={event => onExpand(event.currentTarget)}>
          <SuperAgentMark size={13} strokeWidth={2.2} className="quick-dispatch__pulse-mark" />
          <span>Super Agent 正在后台处理 · 点击展开</span>
          <ArrowUpRight size={13} aria-hidden="true" />
        </button>
      )}
      <div className="quick-dispatch__field">
        {onExpand && (
          <button
            type="button"
            className="quick-dispatch__brand-trigger"
            aria-label="唤醒 Super Agent 居中对话"
            title="唤醒 Super Agent 居中对话 (⌘J)"
            onClick={event => onExpand(event.currentTarget)}
          >
            <SuperAgentMark size={15} strokeWidth={2.2} />
          </button>
        )}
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
            if (!connected && onExpand && command === null && intent === null) {
              onExpand(formRef.current?.querySelector<HTMLButtonElement>('[data-full-dispatch]') ?? (event.currentTarget as unknown as HTMLButtonElement))
              return
            }
            void submit()
          }} />
        {onExpand && <button type="button" className="quick-dispatch__expand" data-full-dispatch
          aria-label="展开完整派活" title="展开完整派活 (⌘J)" onClick={event => onExpand(event.currentTarget)}><ArrowUpRight size={16} aria-hidden="true" /></button>}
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
})
