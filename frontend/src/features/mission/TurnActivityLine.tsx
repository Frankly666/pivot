import { useEffect, useId, useState, useSyncExternalStore } from 'react'
import {
  AlertCircle, Bot, Brain, Check, ChevronRight, Eye, FileText,
  FolderSearch, ListChecks, Loader2, Search, SquareTerminal,
} from 'lucide-react'
import type { TaskEventDto } from '../../contracts/api'
import type { TurnLiveStatus, TurnStatusStep, TurnStatusView, TurnStepKind } from '../../lib/turnStatus'
import { formatClock } from '../../lib/labels'
import type { OrcaChatMessage } from './orcaChatAdapter'
import { chatEventLabel } from './OrcaMessageRow'
import { displaySummary } from './summaryText'
import { AgentCurveLoader, type AgentCurveState } from '../../ui/AgentCurveLoader'

function formatElapsed(sec: number): string {
  if (sec < 60) return `${Math.max(0, sec)}s`
  const min = Math.floor(sec / 60), rem = sec % 60
  return rem ? `${min}m ${rem}s` : `${min}m`
}
function formatMs(ms?: number): string | null {
  if (ms == null || !Number.isFinite(ms)) return null
  if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`
  const sec = ms / 1000
  return sec < 10 ? `${sec.toFixed(1)}s` : `${Math.round(sec)}s`
}

export function stepKindIcon(kind: TurnStepKind | 'artifact' | 'warn' | 'done' | 'gate') {
  switch (kind) {
    case 'search': return Search
    case 'read': return Eye
    case 'find': return FolderSearch
    case 'plan': return ListChecks
    case 'dispatch': return Bot
    case 'think': return Brain
    case 'artifact': return FileText
    case 'warn': return AlertCircle
    case 'done': return Check
    default: return SquareTerminal
  }
}

export function humanizeProcessEvent(event: TaskEventDto): {
  kind: TurnStepKind | 'artifact' | 'warn' | 'done' | 'gate'
  text: string
  raw?: string
  tone?: 'warn' | 'danger' | 'ok' | 'muted'
} {
  const raw = (event.summary || '').trim()
  if (event.kind === 'event_rejected') {
    const text = raw.includes('empty_or_placeholder_conclusion') ? '回执摘要未提取出有效结论，已自动补交'
      : raw.includes('no_action_without_checks_and_reason') ? '回执校验未通过（缺少可核验结论或含待办/否定措辞）' : '回执校验未通过'
    return { kind: 'warn', text, raw, tone: 'warn' }
  }
  if (event.kind === 'coordination_failed') {
    return { kind: 'warn', text: raw.includes('自动重试') ? '汇总遇到波动，已保留记录并自动重试' : '汇总暂未完成，已保留现有记录', raw, tone: 'warn' }
  }
  if (event.kind === 'completed') {
    const clean = raw.replace(/^#+\s*/, '').replace(/\s+##\s.*$/, '').trim()
    const short = clean.length > 56 ? clean.slice(0, 55) + '…' : clean
    return { kind: 'done', text: short ? `执行完成 · ${short}` : '执行完成', raw, tone: 'ok' }
  }
  if (event.kind === 'artifact_registered') {
    const name = raw.replace(/^产物已登记\s+/, '').trim()
    return { kind: 'artifact', text: name ? `已登记产物 · ${name}` : '已登记产物', raw, tone: 'muted' }
  }
  if (event.kind === 'job_leased' || event.kind === 'leased') {
    return { kind: 'dispatch', text: raw.replace(/^Worker (.+) 已领取任务$/, '$1 已领取任务') || 'Worker 已领取任务', raw }
  }
  if (event.kind === 'task_created' || event.kind === 'created') {
    return { kind: 'plan', text: raw ? `创建任务 · ${raw}` : '创建任务', raw }
  }
  if (event.kind === 'job_dispatched') {
    const short = raw.length > 60 ? raw.slice(0, 59) + '…' : raw
    return { kind: 'dispatch', text: short ? `派发步骤 · ${short}` : '派发步骤', raw }
  }
  if (event.kind === 'probe_review') return { kind: 'search', text: raw ? `巡检复核 · ${raw}` : '巡检复核', raw }
  if (event.kind === 'probe_corrected') return { kind: 'warn', text: raw ? `范围纠偏 · ${raw}` : '范围纠偏', raw, tone: 'warn' }
  if (event.kind === 'probe_blocked') return { kind: 'warn', text: raw ? `探针拦截 · ${raw}` : '探针拦截', raw, tone: 'danger' }
  if (event.kind.startsWith('gate_')) return { kind: 'gate', text: chatEventLabel(event.kind), raw }
  if (event.kind === 'progress') {
    const text = displaySummary(raw)
    if (/^读取\s/.test(text)) return { kind: 'read', text: `已${text}`, raw }
    if (/^搜索\s/.test(text)) return { kind: 'search', text: `已${text}`, raw }
    if (/^(查找|列出)\s/.test(text)) return { kind: 'find', text: `已${text}`, raw }
    if (/^(修改|写入)\s/.test(text)) return { kind: 'command', text: `已${text}`, raw }
    if (/^运行命令/.test(text)) return { kind: 'command', text: `已${text}`, raw }
    return { kind: 'command', text: text || '执行中…', raw }
  }
  const label = chatEventLabel(event.kind)
  const text = displaySummary(raw)
  return { kind: 'command', text: text && text !== label ? `${label} · ${text}` : label, raw }
}

function useTick(active: boolean) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    setNow(Date.now())
    const timer = window.setInterval(() => { if (!document.hidden) setNow(Date.now()) }, 1000)
    return () => window.clearInterval(timer)
  }, [active])
  return now
}

function StepRow({ step }: { readonly step: TurnStatusStep }) {
  const Icon = step.status === 'running' ? Loader2 : step.status === 'error' ? AlertCircle : stepKindIcon(step.kind)
  const dur = formatMs(step.duration_ms)
  return (
    <li className="turn-activity__step" data-status={step.status}>
      <Icon size={13} aria-hidden className={step.status === 'running' ? 'turn-activity__spin' : undefined} />
      <span className="turn-activity__step-text" title={step.label}>{step.label}</span>
      {dur && <time className="turn-activity__step-time">{dur}</time>}
    </li>
  )
}

/** Codex-style borderless live status header + expandable steps for a running or just-settled turn. */
export function TurnActivityLine({
  status, fallbackStartedAt, disconnected = false, fallbackLabel, defaultOpen = false,
}: {
  readonly status: TurnLiveStatus | null
  readonly fallbackStartedAt?: number | null
  readonly disconnected?: boolean
  readonly fallbackLabel?: string
  readonly defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  const panelId = useId()
  const live = !status || status.phase !== 'done'
  const now = useTick(live && !disconnected)
  const base = status?.startedAt ?? fallbackStartedAt ?? now
  const end = live ? now : (status?.endedAt ?? status?.updatedAt ?? now)
  const elapsed = Math.max(0, Math.floor((end - base) / 1000))
  const steps = status?.steps ?? []
  const doneSteps = live ? steps.filter(s => s.status === 'done') : []
  const liveSteps = live ? steps.filter(s => s.status !== 'done') : steps
  const liveRunning = live ? liveSteps.filter(s => s.status === 'running') : []
  const thinking = status?.thinking?.trim() || ''
  const curveState: AgentCurveState = disconnected ? 'error' : !live ? 'done'
    : status?.phase === 'tool_running' ? 'working' : status?.phase === 'connecting' ? 'waiting' : 'thinking'
  const label = disconnected ? '等待同步…'
    : live ? (liveRunning.length > 1 ? `正在并行执行 ${liveRunning.length} 项操作…` : (status?.label || fallbackLabel || '正在分析请求…'))
      : (steps.length ? `已完成 ${steps.length} 项操作`
        : (status?.thinkingDurationMs != null ? `已思考 ${formatMs(status.thinkingDurationMs)}` : '已处理'))
  const detailSteps = live && liveRunning.length === 1
    ? liveSteps.filter(s => !(s.status === 'running' && s.label.trim() === label.trim())) : liveSteps
  const hasDetails = detailSteps.length > 0 || !!thinking
  const headContent = (
    <>
      <AgentCurveLoader state={curveState} size={17} className="turn-activity__icon" />
      <span className="turn-activity__label" data-live={live && !disconnected ? '' : undefined}>{label}</span>
      {elapsed >= 1 && <span className="turn-activity__timer">{formatElapsed(elapsed)}</span>}
      {hasDetails && <ChevronRight size={13} aria-hidden className="turn-activity__chevron" />}
    </>
  )
  return (
    <div className="turn-activity" data-turn-activity-line="" data-phase={status?.phase ?? 'connecting'} data-open={open || undefined} data-live={live || undefined} role="status" aria-live="polite">
      {doneSteps.length > 0 && (
        <ul className="turn-activity__done-steps" aria-label="已完成步骤">
          {doneSteps.map(step => (
            <li key={step.id} title={step.label}><span>{step.label}</span>{formatMs(step.duration_ms) && <time>{formatMs(step.duration_ms)}</time>}</li>
          ))}
        </ul>
      )}
      {hasDetails ? (
        <button type="button" className="turn-activity__head" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(v => !v)}>{headContent}</button>
      ) : (
        <div className="turn-activity__head is-static">{headContent}</div>
      )}
      {hasDetails && open && (
        <div id={panelId} className="turn-activity__body">
          {detailSteps.length > 0 && <ul className="turn-activity__steps" aria-label="实时执行步骤">{detailSteps.map(step => <StepRow key={step.id} step={step} />)}</ul>}
          {thinking && <p className="turn-activity__thinking">{thinking}</p>}
        </div>
      )}
    </div>
  )
}

/** Subscribes tightly to TurnStatusView so live tool updates don't re-render the board. */
export function LiveTurnStatus({ view, turnId, taskId, startedAt, disconnected, fallbackLabel }: {
  readonly view: TurnStatusView | undefined
  readonly turnId?: string | null
  readonly taskId?: string | null
  readonly startedAt?: number | null
  readonly disconnected?: boolean
  readonly fallbackLabel?: string
}) {
  const status = useSyncExternalStore(
    view ? view.subscribe : () => () => undefined,
    () => view ? (turnId ? view.get(turnId) : taskId ? view.getActiveForTask(taskId) : null) : null,
    () => null,
  )
  if (!turnId && !status) return null
  if (status?.phase === 'done' && !status.steps.length && !status.thinking) return null
  return <TurnActivityLine status={status} fallbackStartedAt={startedAt} disconnected={disconnected} fallbackLabel={fallbackLabel} />
}

/** Codex-style live Worker progress header + expandable list of real tool calls. */
export function WorkerProgressLine({ messages, startedAt }: {
  readonly messages: readonly OrcaChatMessage[]
  readonly startedAt?: number | null
}) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const steps = messages.flatMap(m => m.event ? [{ id: m.id, event: m.event, ...humanizeProcessEvent(m.event) }] : [])
  const now = useTick(steps.length > 0)
  if (!steps.length) return null
  const latest = steps.at(-1)!
  const base = startedAt && Number.isFinite(startedAt) ? startedAt : (messages[0]?.timestamp || now)
  const elapsed = Math.max(0, Math.floor((now - base) / 1000))
  const activeText = latest.text.replace(/^已/, '正在')
  return (
    <div className="turn-activity" data-worker-progress-line="" data-live="" data-open={open || undefined} role="status" aria-live="polite">
      <button type="button" className="turn-activity__head" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(v => !v)}>
        <AgentCurveLoader state="working" size={17} className="turn-activity__icon" />
        <span className="turn-activity__label" data-live="" title={activeText}>{activeText}</span>
        <span className="turn-activity__timer">{elapsed >= 1 ? `${steps.length} 步 · ${formatElapsed(elapsed)}` : `${steps.length} 步`}</span>
        <ChevronRight size={13} aria-hidden className="turn-activity__chevron" />
      </button>
      {open && (
        <div id={panelId} className="turn-activity__body">
          <ul className="turn-activity__steps" aria-label="执行步骤">
            {steps.map((step, index) => {
              const Icon = stepKindIcon(step.kind)
              return (
                <li key={step.id} className="turn-activity__step" data-tone={step.tone}
                  data-status={index === steps.length - 1 ? 'running' : 'done'}>
                  <Icon size={13} aria-hidden />
                  <span className="turn-activity__step-text" title={step.raw || step.text}>{step.text}</span>
                  <time className="turn-activity__step-time">{formatClock(step.event.occurred_at)}</time>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}

/** Compact, borderless disclosure grouping collapsed task events, retries, and recovered notices. */
export function TaskProcessDisclosure({ group, open, onToggle }: {
  readonly group: readonly OrcaChatMessage[]
  readonly open: boolean
  readonly onToggle: () => void
}) {
  const panelId = useId()
  const retries = group.filter(m => m.event && ['coordination_failed', 'event_rejected', 'transient_error', 'probe_blocked', 'probe_corrected'].includes(m.event.kind)).length
  const artifacts = group.filter(m => m.event?.kind === 'artifact_registered').length
  const suffix = [
    retries > 0 ? `含 ${retries} 次重试/校验` : '',
    artifacts > 0 ? `${artifacts} 份产物` : '',
  ].filter(Boolean).join(' · ')
  const summary = suffix ? `执行过程 · ${group.length} 条记录（${suffix}）` : `执行过程 · ${group.length} 条记录`
  return (
    <div className="turn-activity is-settled" data-task-process="" data-open={open || undefined}>
      <button type="button" className="turn-activity__head" aria-expanded={open} aria-controls={panelId} onClick={onToggle}>
        <ListChecks size={14} aria-hidden className="turn-activity__icon" />
        <span className="turn-activity__label">{summary}</span>
        <ChevronRight size={13} aria-hidden className="turn-activity__chevron" />
      </button>
      {open && (
        <div id={panelId} className="turn-activity__body">
          <ul className="turn-activity__steps" aria-label="执行过程详情">
            {group.map(message => {
              if (message.role === 'reasoning') {
                const text = message.text.replace(/\s+/g, ' ').trim()
                return (
                  <li key={message.id} className="turn-activity__step" data-tone="muted">
                    <Brain size={13} aria-hidden />
                    <span className="turn-activity__step-text" title={message.text}>思考 · {text}</span>
                  </li>
                )
              }
              if (message.event) {
                const info = humanizeProcessEvent(message.event)
                const Icon = stepKindIcon(info.kind)
                return (
                  <li key={message.id} className="turn-activity__step" data-tone={info.tone}>
                    <Icon size={13} aria-hidden />
                    <span className="turn-activity__step-text" title={info.raw || info.text}>{info.text}</span>
                    {message.event.occurred_at && <time className="turn-activity__step-time">{formatClock(message.event.occurred_at)}</time>}
                  </li>
                )
              }
              const text = message.text.replace(/\s+/g, ' ').trim()
              return (
                <li key={message.id} className="turn-activity__step" data-tone="muted">
                  <Bot size={13} aria-hidden />
                  <span className="turn-activity__step-text" title={message.text}>{text}</span>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}
