import { useId, useState, useSyncExternalStore } from 'react'
import { AlertCircle, Bot, Brain, ChevronRight, Loader2, ListChecks } from 'lucide-react'
import type { TurnLiveStatus, TurnStatusStep, TurnStatusView } from '../../lib/turnStatus'
import { formatClock } from '../../lib/labels'
import type { OrcaChatMessage } from './orcaChatAdapter'
import { AgentCurveLoader, type AgentCurveState } from '../../ui/AgentCurveLoader'
import { formatElapsed, formatMs, humanizeProcessEvent, phaseIndex, stepKindIcon, useActivityTick } from './turnActivityHelpers'
import './turnActivity.css'

export { formatElapsed, formatMs, humanizeProcessEvent, stepKindIcon }

function StepRow({ step }: { readonly step: TurnStatusStep }) {
  const Icon = step.status === 'running' ? Loader2 : step.status === 'error' ? AlertCircle : stepKindIcon(step.kind)
  const dur = formatMs(step.duration_ms)
  return <li className="turn-activity__step" data-status={step.status}><Icon size={13} aria-hidden className={step.status === 'running' ? 'turn-activity__spin' : undefined} /><span className="turn-activity__step-text" title={step.label}>{step.label}</span>{dur && <time className="turn-activity__step-time">{dur}</time>}</li>
}

function PhaseRail({ status, live }: { readonly status: TurnLiveStatus | null; readonly live: boolean }) {
  if (!live || !status) return null
  const current = phaseIndex(status.phase)
  return <ol className="turn-activity__phases" aria-label="实时阶段"><li data-phase-state={current >= 0 ? 'active' : undefined}>理解目标</li><li data-phase-state={current >= 1 ? 'active' : undefined}>检索上下文 / 能力目录</li><li data-phase-state={current >= 2 ? 'active' : undefined}>生成决策 / 派单</li></ol>
}

export function TurnActivityLine({ status, fallbackStartedAt, disconnected = false, fallbackLabel, defaultOpen = false }: {
  readonly status: TurnLiveStatus | null
  readonly fallbackStartedAt?: number | null
  readonly disconnected?: boolean
  readonly fallbackLabel?: string
  readonly defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  const panelId = useId()
  const live = !status || status.phase !== 'done'
  const now = useActivityTick(live && !disconnected)
  const base = status?.startedAt ?? fallbackStartedAt ?? now
  const end = live ? now : (status?.endedAt ?? status?.updatedAt ?? now)
  const elapsed = Math.max(0, Math.floor((end - base) / 1000))
  const steps = status?.steps ?? []
  const detailSteps = live ? steps.filter(step => step.status !== 'done') : steps
  const running = detailSteps.filter(step => step.status === 'running')
  const thinking = status?.thinking?.trim() || ''
  const curveState: AgentCurveState = disconnected ? 'error' : !live ? 'done' : status?.phase === 'tool_running' ? 'working' : status?.phase === 'connecting' ? 'waiting' : 'thinking'
  const label = disconnected ? '等待同步…' : live ? (running.length > 1 ? `正在并行执行 ${running.length} 项操作…` : (status?.label || fallbackLabel || '正在分析请求…')) : steps.length ? `已完成 ${steps.length} 步` : '路由思考'
  const durLabel = elapsed >= 1 ? formatElapsed(elapsed) : (!live && status?.thinkingDurationMs ? formatMs(status.thinkingDurationMs) : '')
  const hasDetails = detailSteps.length > 0 || Boolean(thinking) || live
  return <div className="turn-activity" data-turn-activity-line="" data-phase={status?.phase ?? 'connecting'} data-open={open || undefined} data-live={live || undefined} role="status" aria-live="polite">
    <PhaseRail status={status} live={live} />
    {hasDetails ? <button type="button" className="turn-activity__head" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(value => !value)}>
      <AgentCurveLoader state={curveState} size={17} className="turn-activity__icon" /><span className="turn-activity__label" data-live={live && !disconnected ? '' : undefined}>{label}</span>{durLabel && <span className="turn-activity__timer">{durLabel}</span>}<ChevronRight size={13} aria-hidden className="turn-activity__chevron" />
    </button> : <div className="turn-activity__head is-static"><AgentCurveLoader state={curveState} size={17} className="turn-activity__icon" /><span className="turn-activity__label">{label}</span></div>}
    {hasDetails && open && <div id={panelId} className="turn-activity__body">
      {detailSteps.length > 0 && <ul className="turn-activity__steps" aria-label={live ? '实时执行步骤' : '执行时间轴'}>{detailSteps.map(step => <StepRow key={step.id} step={step} />)}</ul>}
      {thinking && <p className="turn-activity__thinking">{thinking}</p>}
    </div>}
  </div>
}

export function LiveTurnStatus({ view, turnId, taskId, startedAt, disconnected, fallbackLabel }: {
  readonly view: TurnStatusView | undefined
  readonly turnId?: string | null
  readonly taskId?: string | null
  readonly startedAt?: number | null
  readonly disconnected?: boolean
  readonly fallbackLabel?: string
}) {
  const status = useSyncExternalStore(view ? view.subscribe : () => () => undefined, () => view ? (turnId ? view.get(turnId) : taskId ? view.getActiveForTask(taskId) : null) : null, () => null)
  if (!turnId && !status) return null
  if (status?.phase === 'done' && !status.steps.length && !status.thinking) return null
  return <TurnActivityLine status={status} fallbackStartedAt={startedAt} disconnected={disconnected} fallbackLabel={fallbackLabel} />
}

export function WorkerProgressLine({ messages, startedAt }: { readonly messages: readonly OrcaChatMessage[]; readonly startedAt?: number | null }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const steps = messages.flatMap(message => message.event ? [{ id: message.id, event: message.event, ...humanizeProcessEvent(message.event) }] : [])
  const now = useActivityTick(steps.length > 0)
  if (!steps.length) return null
  const latest = steps.at(-1)!
  const base = startedAt && Number.isFinite(startedAt) ? startedAt : (messages[0]?.timestamp || now)
  const elapsed = Math.max(0, Math.floor((now - base) / 1000))
  return <div className="turn-activity" data-worker-progress-line="" data-live="" data-open={open || undefined} role="status" aria-live="polite">
    <button type="button" className="turn-activity__head" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(value => !value)}><AgentCurveLoader state="working" size={17} className="turn-activity__icon" /><span className="turn-activity__label" data-live="">{latest.text.replace(/^已/, '正在')}</span><span className="turn-activity__timer">{steps.length} 步 · {formatElapsed(elapsed)}</span><ChevronRight size={13} aria-hidden className="turn-activity__chevron" /></button>
    {open && <div id={panelId} className="turn-activity__body"><ul className="turn-activity__steps" aria-label="执行步骤">{steps.map((step, index) => { const Icon = stepKindIcon(step.kind); return <li key={step.id} className="turn-activity__step" data-tone={step.tone} data-status={index === steps.length - 1 ? 'running' : 'done'}><Icon size={13} aria-hidden /><span className="turn-activity__step-text" title={step.raw || step.text}>{step.text}</span><time className="turn-activity__step-time">{formatClock(step.event.occurred_at)}</time></li> })}</ul></div>}
  </div>
}

export function TaskProcessDisclosure({ group, open, onToggle }: { readonly group: readonly OrcaChatMessage[]; readonly open: boolean; readonly onToggle: () => void }) {
  const panelId = useId()
  const retries = group.filter(message => message.event && ['coordination_failed', 'event_rejected', 'transient_error', 'probe_blocked', 'probe_corrected'].includes(message.event.kind)).length
  const artifacts = group.filter(message => message.event?.kind === 'artifact_registered').length
  const suffix = [retries > 0 ? `含 ${retries} 次重试/校验` : '', artifacts > 0 ? `${artifacts} 份产物` : ''].filter(Boolean).join(' · ')
  const summary = suffix ? `执行过程 · ${group.length} 条记录（${suffix}）` : `执行过程 · ${group.length} 条记录`
  return <div className="turn-activity is-settled" data-task-process="" data-open={open || undefined}>
    <button type="button" className="turn-activity__head" aria-expanded={open} aria-controls={panelId} onClick={onToggle}><ListChecks size={14} aria-hidden className="turn-activity__icon" /><span className="turn-activity__label">{summary}</span><ChevronRight size={13} aria-hidden className="turn-activity__chevron" /></button>
    {open && <div id={panelId} className="turn-activity__body"><ul className="turn-activity__steps" aria-label="执行过程详情">{group.map(message => {
      if (message.role === 'reasoning') return <li key={message.id} className="turn-activity__step" data-tone="muted"><Brain size={13} aria-hidden /><span className="turn-activity__step-text" title={message.text}>思考 · {message.text.replace(/\s+/g, ' ').trim()}</span></li>
      if (message.event) { const info = humanizeProcessEvent(message.event); const Icon = stepKindIcon(info.kind); return <li key={message.id} className="turn-activity__step" data-tone={info.tone}><Icon size={13} aria-hidden /><span className="turn-activity__step-text" title={info.raw || info.text}>{info.text}</span>{message.event.occurred_at && <time className="turn-activity__step-time">{formatClock(message.event.occurred_at)}</time>}</li> }
      return <li key={message.id} className="turn-activity__step" data-tone="muted"><Bot size={13} aria-hidden /><span className="turn-activity__step-text" title={message.text}>{message.text.replace(/\s+/g, ' ').trim()}</span></li>
    })}</ul></div>}
  </div>
}
