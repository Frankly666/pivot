import { useId, useMemo, useState, type ReactNode } from 'react'
import { AlertCircle, Bot, Check, ChevronDown, ChevronRight, Clock3, GitBranch, LoaderCircle, X } from 'lucide-react'
import type { CardAction, CardActionRequest, GateDto, WorkItemDto, WorkerNodeDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import type { DispatchCall } from './orcaGlobal'
import { actionContext } from './cardActions'
import { taskPresentation, type TaskPresentation } from './workerPresentation'
import { WorkActivityLabel } from './WorkActivity'
import './InlineDispatchCard.css'

type ActionHandler = (request: CardActionRequest) => Promise<void>

export interface InlineDispatchCardProps {
  readonly calls?: readonly DispatchCall[]
  readonly tasks?: readonly WorkItemDto[]
  readonly task?: WorkItemDto
  readonly gates?: readonly GateDto[]
  readonly state?: { readonly items: readonly WorkItemDto[]; readonly gates: readonly GateDto[]; readonly workers?: readonly WorkerNodeDto[] }
  readonly onAction?: ActionHandler
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly defaultOpen?: boolean
  readonly openOverride?: boolean
  readonly setOpenOverride?: (next: boolean) => void
}
type DispatchEntry = { readonly call?: DispatchCall; readonly task?: WorkItemDto }

function relativeTime(value?: string | null): string {
  if (!value) return ''
  const age = Math.max(0, Date.now() - Date.parse(value))
  if (!Number.isFinite(age)) return ''
  const seconds = Math.floor(age / 1000)
  if (seconds < 60) return `${seconds}s 前`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m 前`
  return `${Math.floor(minutes / 60)}h 前`
}

function textValue(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function inlineCode(text: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let cursor = 0
  let opening = -1
  for (let index = 0; index < text.length; index += 1) {
    if (text[index] !== '`') continue
    if (opening < 0) {
      if (cursor < index) nodes.push(<span key={`text-${cursor}`}>{text.slice(cursor, index)}</span>)
      opening = index
      cursor = index + 1
      continue
    }
    if (index === opening + 1) {
      nodes.push(<span key={`empty-${opening}`}>``</span>)
    } else {
      nodes.push(<code key={`code-${opening}`}>{text.slice(opening + 1, index)}</code>)
    }
    opening = -1
    cursor = index + 1
  }
  if (opening >= 0) {
    nodes.push(<span key={`unclosed-${opening}`}>{text.slice(opening)}</span>)
  } else if (cursor < text.length) {
    nodes.push(<span key={`text-${cursor}`}>{text.slice(cursor)}</span>)
  }
  return nodes
}

function agentLabel(task: WorkItemDto): string {
  const job = task.active_job
  const raw = textValue(job?.executor) || textValue(task.model_policy?.executor)
  const names: Record<string, string> = { codex: 'Codex', claude: 'Claude Code', 'claude-code': 'Claude Code', gemini: 'Gemini CLI', 'gemini-cli': 'Gemini CLI', pi: 'Pi', opencode: 'OpenCode', goose: 'Goose' }
  const executor = names[raw.toLowerCase()] || raw
  const node = textValue(job?.worker_name)
  return [executor, node].filter(Boolean).join(' · ') || '自动路由'
}

function gateText(gate: GateDto): string {
  return textValue(gate.payload.summary) || textValue(gate.payload.question) || '请处理这项门禁。'
}

function statusIcon(presentation: TaskPresentation) {
  if (presentation.tone === 'done') return Check
  if (presentation.tone === 'error') return X
  if (presentation.tone === 'active') return LoaderCircle
  if (presentation.tone === 'waiting') return Clock3
  return Bot
}

function gateActions(gate: GateDto): readonly CardAction[] {
  if (gate.kind !== 'approval') return []
  return [
    { id: 'gate:approve', kind: 'command', label: '批准', tone: 'primary' },
    { id: 'gate:reject', kind: 'command', label: '拒绝', tone: 'danger' },
  ]
}

function DispatchTaskCard({ call, task, gates, onAction, onOpenTask }: {
  readonly call?: DispatchCall
  readonly task?: WorkItemDto
  readonly gates: readonly GateDto[]
  readonly onAction?: ActionHandler
  readonly onOpenTask?: (item: WorkItemDto) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const relative = useMemo(() => relativeTime(task?.updated_at), [task?.updated_at])
  if (!task) {
    const fact = call?.presentation ?? { phase: 'sync', label: '等待同步', tone: 'plain' as const }
    return <button type="button" className="pivot-roster inline-dispatch-card__missing" disabled data-dispatch-status={fact.phase} data-fact-tone={fact.tone}><Bot aria-hidden size={16} /><span>{call?.input || '关联任务'}</span><small>{fact.label}</small></button>
  }
  const presentation = call?.presentation ?? taskPresentation(task, { gates })
  const Icon = statusIcon(presentation)
  const gate = gates.find(item => item.task_id === task.id && item.state === 'open')
  const latest = textValue(task.progress_summary) || textValue(task.latest_result) || textValue(task.next_action)
  const detailLabel = task.artifacts.length || task.repo ? '详情 / Diff' : '查看详情'
  const submit = async (action: CardAction) => {
    if (!onAction || !gate || busy) return
    setBusy(true); setError('')
    try {
      await onAction({ action, context: actionContext(task, gates, action), commandId: uid('dispatch-gate') })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '提交失败，请重试')
    } finally { setBusy(false) }
  }
  return (
    <article className="inline-dispatch-card" data-dispatch-task={task.id} data-dispatch-phase={presentation.phase}>
      <header className="inline-dispatch-card__head">
      <span className="inline-dispatch-card__status" data-tone={presentation.tone}>
          <Icon size={14} aria-hidden className={presentation.tone === 'active' ? 'inline-dispatch-card__spin' : undefined} />
          <span>{presentation.label}</span>
        </span>
        {call?.workerClaimed && call.referenceFact && <small className="inline-dispatch-card__fact"><WorkActivityLabel fact="worker-claimed" /> · <WorkActivityLabel fact={call.referenceFact} /></small>}
        <span className="inline-dispatch-card__agent"><Bot size={12} aria-hidden />{agentLabel(task)}</span>
      </header>
      <p className="inline-dispatch-card__goal">{task.goal}</p>
      {latest && <p className="inline-dispatch-card__progress">{inlineCode(latest)}</p>}
      <div className="inline-dispatch-card__meta inline-dispatch-card__foot">
        <span className="inline-dispatch-card__agent" title={task.model_policy?.model || undefined}><GitBranch size={12} aria-hidden />{task.model_policy?.model || task.plugin}</span>
        <time>{relative}</time>
        <button type="button" className="inline-dispatch-card__detail" disabled={!onOpenTask} onClick={() => onOpenTask?.(task)}>
          <span>{detailLabel}</span><ChevronRight size={13} aria-hidden />
        </button>
      </div>
      {gate && (
        <div className="inline-dispatch-card__gate" data-gate-kind={gate.kind}>
          <div className="inline-dispatch-card__gate-copy"><AlertCircle size={13} aria-hidden /><span>{inlineCode(`${gate.kind === 'approval' ? '待审批' : gate.kind === 'clarify' ? '待答复' : '待验收'} · ${gateText(gate)}`)}</span></div>
          {gate.kind === 'approval' && onAction ? <div className="inline-dispatch-card__gate-actions">
            {gateActions(gate).map(action => <button key={action.id} type="button" disabled={busy} aria-busy={busy || undefined} data-tone={action.tone} onClick={() => void submit(action)}>{action.label}</button>)}
          </div> : <button type="button" className="inline-dispatch-card__answer" disabled={!onOpenTask} onClick={() => onOpenTask?.(task)}>前往答复</button>}
          {busy && <span className="inline-dispatch-card__busy" role="status">提交中…</span>}
          {error && <span className="inline-dispatch-card__error" role="alert">{error}</span>}
        </div>
      )}
    </article>
  )
}

export function InlineDispatchCard({ calls, tasks, task, gates = [], state, onAction, onOpenTask, defaultOpen = true, openOverride, setOpenOverride }: InlineDispatchCardProps) {
  const effectiveGates = gates.length ? gates : state?.gates ?? []
  const entries: readonly DispatchEntry[] = calls?.length ? calls.map(call => ({ call, task: call.task })) : (tasks ?? (task ? [task] : state?.items ?? [])).map(item => ({ task: item }))
  const valid = entries.filter(entry => Boolean(entry.task) || Boolean(entry.call))
  const [openState, setOpenState] = useState(defaultOpen)
  const open = openOverride ?? openState
  const setOpen = (next: boolean) => { if (setOpenOverride) setOpenOverride(next); else setOpenState(next) }
  const listId = useId()
  if (!valid.length) return null
  const counts = valid.reduce<Record<string, number>>((result, entry) => {
    const phase = entry.call?.presentation?.phase ?? (entry.task ? taskPresentation(entry.task, { gates: effectiveGates }).phase : 'sync')
    result[phase] = (result[phase] || 0) + 1
    return result
  }, {})
  const activeCount = (counts.progress || 0) + (counts.coordinating || 0) + (counts.claimed || 0)
  const approvalCount = (counts.approval || 0) + (counts.clarify || 0) + (counts.review || 0)
  const summaryParts = [`${valid.length} 项任务`]
  if (activeCount) summaryParts.push(`${activeCount} 执行中`)
  if (approvalCount) summaryParts.push(`${approvalCount} 待审批`)
  if (counts.waiting) summaryParts.push(`${counts.waiting} 待处理`)
  if (counts.done) summaryParts.push(`${counts.done} 已完成`)
  if (counts.failed) summaryParts.push(`${counts.failed} 失败`)
  const summary = summaryParts.join(' · ')
  return (
    <div className="inline-dispatch-group" data-native-chat-subagent-run="">
      {valid.length > 1 && <button type="button" className="inline-dispatch-group__head" aria-expanded={open} aria-controls={listId} onClick={() => setOpen(!open)}><Bot size={15} aria-hidden /><strong>{summary}</strong><ChevronDown size={14} aria-hidden className={open ? 'is-open' : undefined} /></button>}
      {(valid.length === 1 || open) && <div id={valid.length > 1 ? listId : undefined} className="inline-dispatch-group__list">{valid.map(entry => <DispatchTaskCard key={entry.call?.id ?? entry.task?.id ?? 'dispatch'} call={entry.call} task={entry.task} gates={effectiveGates} onAction={onAction} onOpenTask={onOpenTask} />)}</div>}
    </div>
  )
}

export function OrcaDispatchedRoster(props: InlineDispatchCardProps & { readonly disclosure?: { open: boolean; setOpen: (next: boolean) => void } }) {
  return <InlineDispatchCard {...props} defaultOpen={props.disclosure?.open ?? true} openOverride={props.disclosure?.open} setOpenOverride={props.disclosure?.setOpen} />
}
