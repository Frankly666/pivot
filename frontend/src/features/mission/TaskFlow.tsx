import { useMemo, useRef, useState, type CSSProperties } from 'react'
import { AlertTriangle, Brain, Check, ChevronRight, FileText, GitBranch, Monitor, SquareTerminal } from 'lucide-react'
import type { GateDto, TaskEventDto, WalkerDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { eventLabel, formatClock } from '../../lib/labels'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import { displaySummary, isRedundantGateSummary } from './summaryText'
import { ProbeActions } from './ProbeActions'
import { TaskEquipment } from './TaskEquipment'
import { closeDetails, DetailNotice, EventEvidence, type DetailState } from './EventEvidence'
import { Report } from './TaskBrief'
import { abnormal, alerts, durationLabel, formatOffset, supersededEvent, taskFlow, progressFromOrderedEvents, type FlowLease } from './taskFlowModel'
import { LiveElapsed, TaskProgressSummary } from './TaskProgressStrip'
import './taskFlow.css'

interface Props {
  detailState?: DetailState
  paused?: boolean
  gates?: readonly GateDto[]
  item: WorkItemDto
  events: readonly TaskEventDto[]
  workers: readonly WorkerNodeDto[]
  connected: boolean
  active?: boolean
  walkers?: readonly WalkerDto[]
  transport?: KernelTransport
  onTerminal?: (walker: WalkerDto) => void
}
const x = (slot: number) => 14 + slot * 24
const filters = ['全部', '节点协作', '异常']

function Rail({ tracks, id, focus, limit, liveLease }: { liveLease?: string; tracks: FlowLease[]; id: string; focus: string; limit: number }) {
  return <svg className="trace-lines" width={x(limit) + 14} height="100%" aria-hidden>
    <path d="M14 0V22" /><line x1="14" x2="14" y1="22" y2="100%" />
    {tracks.filter(t => t.slot <= limit).map(t => {
      const dx = x(t.slot)
      const isLive = t.running && t.id === liveLease
      const isFocused = !!focus && focus === t.actor
      return <g key={t.id} stroke={isLive ? 'var(--trace-accent)' : isFocused ? 'var(--trace-muted)' : 'var(--trace-line)'}
        opacity={focus && !isFocused ? .15 : 1}
        className={isLive ? 'trace-live' : ''}>
        <path d={t.id === id ? `M14 0 C14 13 ${dx} 6 ${dx} 22` : `M${dx} 0V22`} />
        {t.release === id ? <path d={`M${dx} 22 C${dx} 40 14 30 14 46`} /> : <line x1={dx} x2={dx} y1="22" y2="100%" />}
      </g>
    })}
  </svg>
}

export function TaskFlow({ gates = [], item, events, detailState = 'ready', paused, workers, connected, active = true, walkers = [], onTerminal, transport }: Props) {
  const [filter, setFilter] = useState(0)
  const [focus, setFocus] = useState('')
  const [wide, setWide] = useState(false)
  const state = !connected && detailState === 'ready' ? 'stale' : detailState
  const available = state !== 'loading' && state !== 'failed'
  const { rows, leases, ordered } = useMemo(() => taskFlow(item, available ? events : [], 0), [item, available, events])
  const progress = useMemo(() => progressFromOrderedEvents(item, ordered, { gates, connected, paused, detailState }),
    [item, ordered, gates, connected, paused, detailState])
  const liveLease = active ? progress.liveLease : undefined
  const max = leases.reduce((n, l) => Math.max(n, l.slot), 0)
  const limit = wide ? max : Math.min(max, 3)
  const visible = rows.filter(({ lane, event }) => (filter === 0 || (filter === 1 ? lane : abnormal(event.kind))) && (!lane || lane.slot <= limit))
  const list = useRef<HTMLOListElement>(null)
  const scope = `${item.id}:${filter}:${wide}`
  const history = useHistoryWindow(visible, { scope, id: row => row.event.id })
  // On small screens compress only the horizontal distance between lanes,
  // never the node buttons or event text. The graph and hit targets share a scale.
  const rails = {
    '--trace-span': `${x(limit) - x(0)}px`,
    '--trace-scale': filter === 2 ? 0 : Math.min(2 / 3, 2 / Math.max(1, limit)),
  } as CSSProperties
  return <section className="trace" aria-label="执行流程" style={rails}>
    <TaskProgressSummary progress={progress} active={active} />
    <header className="trace-toolbar">
      <div className="trace-filters" role="group" aria-label="流程筛选">
        {filters.map((text, i) => <button key={text} type="button" aria-pressed={filter === i} onClick={() => { setFilter(i); setFocus('') }}>{text}</button>)}
      </div>
      {max > 3 && <button type="button" className="trace-branches" onClick={() => setWide(!wide)} aria-expanded={wide}
        aria-label={wide ? '收起额外并行分支' : `展开另外 ${max - 3} 条并行分支`}>{wide ? '收起' : `+${max - 3}`}</button>}
      <div className="trace-meta">
        {item.model_policy?.model && <small title={item.model_policy.model}>{item.model_policy.model.split('/').pop()}</small>}
        {(visible.length > 0 || state === 'ready') && <span>{visible.length} 步</span>}
      </div>
    </header>
    {transport && <TaskEquipment id={item.id} transport={transport} />}
    <DetailNotice state={state} />
    {!visible.length && (state === 'ready' || rows.length > 0) && <p className="pivot-empty" role="status">{filter ? '没有匹配的事件' : '暂无执行记录'}</p>}
    {(history.count > 0 || history.expanded) && <div className="history-controls">
      <EarlierRows history={history} noun="事件" onOlder={() => {
        if (list.current) list.current.scrollTop = 0
      }} />
      <button type="button" className="history-earlier" onClick={() => {
        list.current?.lastElementChild?.scrollIntoView({ block: 'end' })
        history.reset()
      }}>跳到最新</button>
    </div>}
    <ol key={scope} ref={list} start={history.start + 1} aria-label="执行事件">{history.shown.map(({ event: e, lane, tracks }) => {
      const start = e.kind === 'job_leased'
      const historical = supersededEvent(item, e)
      const alert = !historical && abnormal(e.kind)
      const name = workers.find(w => w.id === lane?.actor)?.name || (start && /^Worker (.+) 已领取任务$/.exec(e.summary)?.[1]) || lane?.actor
      const Icon = alert ? AlertTriangle : start ? Monitor : e.thinking ? Brain : e.kind === 'completed' ? Check : e.kind === 'artifact_registered' ? FileText : GitBranch
      const receiptRejected = e.kind === 'terminal_failure' && e.summary.includes('回执补正仍被拒绝')
      const title = historical ? '协调记录' : alerts.has(e.kind) ? '探针拦截' : receiptRejected ? '回执校验未通过' : start ? name : e.thinking ? '思考' : eventLabel(e.kind)
      const rawSummary = displaySummary(e.summary)
      const summary = isRedundantGateSummary(e.kind, rawSummary) ? '' : rawSummary
      const candidates = lane ? walkers.filter(w => lane.job ? w.job_id === lane.job : w.worker_id === lane.actor) : []
      const target = candidates.length === 1 ? candidates[0] : undefined
      const files = e.kind === 'artifact_registered' && e.artifact_sha256 ? item.artifacts.filter(f => e.artifact_sha256 === f.sha256) : []
      const duration = start && lane && (lane.end != null ? formatOffset(lane.end - lane.start)
        : lane.running && lane.id === liveLease ? <LiveElapsed start={lane.start} /> : null)
      const isLiveStart = start && !!lane && lane.running && lane.id === liveLease
      const routine = !alert && !start && !e.thinking && e.kind === 'progress'
      const nodeTone = alert ? 'danger' : e.kind === 'completed' ? 'ok' : isLiveStart ? 'active' : 'neutral'
      return <li key={e.id} data-alert={alert || undefined} data-focus={focus && (lane?.actor === focus ? 'on' : 'off') || undefined}
        data-event-kind={e.kind}
        style={{ '--trace-slot': `${x(lane?.slot ?? 0) - x(0)}px` } as CSSProperties}>
        {filter !== 2 && <div className="trace-rail" aria-hidden><Rail liveLease={liveLease} tracks={tracks} limit={limit} id={e.id} focus={focus} /></div>}
        <button type="button" className="trace-node" data-node-tone={nodeTone} data-routine={routine || undefined}
          title={name ? `高亮 ${name}` : '任务主线'} aria-label={name ? `高亮 ${name}` : '任务主线'} aria-pressed={!!focus && lane?.actor === focus}
          onClick={() => setFocus(lane && lane.actor !== focus ? lane.actor : '')}>{routine ? null : <Icon size={12} />}</button>
        <details className="trace-step" data-routine={routine || undefined} onKeyDown={closeDetails}>
          <summary data-lease={start || undefined}><strong>{routine && summary ? summary : title}</strong>{duration && <small>{duration}</small>}
            <time dateTime={e.occurred_at}>{formatClock(e.occurred_at)}</time><ChevronRight size={16} aria-hidden /></summary>
          <div className="trace-detail">
            <code>{[e.actor, e.kind, e.step_id, e.branch_id, e.role_label, e.template_name || e.template_slug].filter(Boolean).join(' · ')}</code>
            {e.thinking_duration_ms != null && e.thinking && <span>{durationLabel(e.thinking_duration_ms)}</span>}
            {e.thinking && <p>{e.thinking}</p>}
            {e.tool_args && <pre>{JSON.stringify(e.tool_args, null, 2)}</pre>}
            <EventEvidence event={e} />
            {e.kind === 'artifact_registered' && !files.length && <span>此记录未关联可用文件</span>}
            {transport && files.map(file => <Report key={file.sha256} file={file} transport={transport} />)}
          </div>
        </details>
        {summary && !routine && !start && summary !== title && summary !== e.thinking && <p className="trace-summary">{summary}</p>}
        {(e.template_name || e.template_slug) && <small data-template-badge={e.template_slug ?? undefined}>模板 · {e.template_name || e.template_slug}</small>}
        {e.equipment?.map(ref => <small key={ref.kind + ref.slug}>{ref.kind.toUpperCase()} · {ref.slug}</small>)}
        {alerts.has(e.kind) && e.gate_id && transport && gates.some(g => g.id === e.gate_id && g.state === 'open' && g.task_id === item.id && g.session_id === item.session_id) &&
          <fieldset disabled={state !== 'ready'} className="m-0 min-w-0 border-0 p-0"><ProbeActions gate={e.gate_id} transport={transport} /></fieldset>}
        {(start || alert) && target && onTerminal && <button type="button" className="trace-terminal" onClick={() => onTerminal(target)}><SquareTerminal size={16} aria-hidden />打开终端</button>}
      </li>
    })}</ol>
  </section>
}
