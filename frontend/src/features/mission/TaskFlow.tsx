import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, Brain, Check, ChevronRight, FileText, GitBranch, Monitor, SquareTerminal } from 'lucide-react'
import type { GateDto, TaskEventDto, WalkerDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { eventLabel, formatClock } from '../../lib/labels'
import { displaySummary } from './summaryText'
import { Report } from './TaskBrief'
import { abnormal, alerts, durationLabel, formatOffset, taskFlow, type FlowLease } from './taskFlowModel'
import './taskFlow.css'

interface Props {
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
const palette = ['var(--accent)', 'var(--status-running)', 'var(--status-approval)', 'var(--status-review)']
const color = (l?: FlowLease) => l ? palette[l.index % palette.length] : 'var(--text-secondary)'
const x = (slot: number) => 14 + slot * 24
const filters = ['全部', '节点协作', '异常']

function Rail({ tracks, id, focus, limit }: { tracks: FlowLease[]; id: string; focus: string; limit: number }) {
  return <svg className="trace-lines" width={x(limit) + 14} height="100%" aria-hidden>
    <path d="M14 0V22" /><line x1="14" x2="14" y1="22" y2="100%" />
    {tracks.filter(t => t.slot <= limit).map(t => {
      const dx = x(t.slot)
      return <g key={t.id} stroke={color(t)} opacity={focus && focus !== t.actor ? .15 : 1}
        className={t.running ? 'trace-live' : ''}>
        <path d={t.id === id ? `M14 0 C14 13 ${dx} 6 ${dx} 22` : `M${dx} 0V22`} />
        {t.release === id ? <path d={`M${dx} 22 C${dx} 40 14 30 14 46`} /> : <line x1={dx} x2={dx} y1="22" y2="100%" />}
      </g>
    })}
  </svg>
}

import { ProbeActions } from './ProbeActions'
import { TaskEquipment } from './TaskEquipment'

export function TaskFlow({ gates = [], item, events, workers, connected, active = true, walkers = [], onTerminal, transport }: Props) {
  const [filter, setFilter] = useState(0)
  const [focus, setFocus] = useState('')
  const [wide, setWide] = useState(false)
  const [now, tick] = useState(Date.now)
  const { rows, leases, live, end } = useMemo(() => taskFlow(item, events, connected ? now : 0), [item, events, connected, now])
  useEffect(() => {
    if (!live || !connected || !active) return
    tick(Date.now())
    const timer = window.setInterval(() => tick(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [live, connected, active])
  const max = leases.reduce((n, l) => Math.max(n, l.slot), 0)
  const limit = wide ? max : Math.min(max, 3)
  const visible = rows.filter(({ lane, event }) => (filter === 0 || (filter === 1 ? lane : abnormal(event.kind))) && (!lane || lane.slot <= limit))
  return <section className="trace" aria-label="执行流程">
    <header>{filters.map((text, i) => <button key={text} aria-pressed={filter === i} onClick={() => { setFilter(i); setFocus('') }}>{text}</button>)}
      {max > 3 && <button onClick={() => setWide(!wide)} aria-expanded={wide}>{wide ? '收起' : `+${max - 3}`}</button>}
      {item.model_policy?.model && <small>{item.model_policy.model.split('/').pop()}</small>}
      <span>{visible.length} 步</span>
    </header>
    {transport && <TaskEquipment id={item.id} transport={transport} />}
    {!visible.length && <p className="pivot-empty">{filter ? '没有匹配的事件' : '暂无执行记录'}</p>}
    <ol>{visible.map(({ event: e, lane, tracks }) => {
      const start = e.kind === 'job_leased'
      const alert = abnormal(e.kind)
      const name = workers.find(w => w.id === lane?.actor)?.name || (start && /^Worker (.+) 已领取任务$/.exec(e.summary)?.[1]) || lane?.actor
      const Icon = alert ? AlertTriangle : start ? Monitor : e.thinking ? Brain : e.kind === 'completed' ? Check : e.kind === 'artifact_registered' ? FileText : GitBranch
      const title = alerts.has(e.kind) ? '探针拦截' : start ? name : e.thinking ? '思考' : eventLabel(e.kind)
      const summary = displaySummary(e.summary)
      const candidates = lane ? walkers.filter(w => lane.job ? w.job_id === lane.job : w.worker_id === lane.actor) : []
      const target = candidates.length === 1 ? candidates[0] : undefined
      const files = e.kind === 'artifact_registered' ? item.artifacts.filter(f => e.artifact_sha256 ? e.artifact_sha256 === f.sha256 : item.artifacts.length === 1 || (f.title && summary.includes(f.title))) : []
      const duration = lane && (lane.end ?? (lane.running ? end : null))
      const ink = alert ? 'var(--danger)' : e.kind === 'completed' ? 'var(--status-running)' : color(lane)
      return <li key={e.id} data-alert={alert || undefined} data-focus={focus && (lane?.actor === focus ? 'on' : 'off') || undefined}
        style={{ paddingLeft: x(limit) + 22, minWidth: x(limit) + 240 }}>
        {filter !== 2 && <Rail tracks={tracks} limit={limit} id={e.id} focus={focus} />}
        <button className="trace-node" style={{ left: x(lane?.slot ?? 0) - 11, color: ink }}
          title={name ? `高亮 ${name}` : '任务主线'} aria-pressed={!!focus && lane?.actor === focus}
          onClick={() => setFocus(lane && lane.actor !== focus ? lane.actor : '')}><Icon size={13} /></button>
        <details>
          <summary><strong>{title}</strong>{start && lane && duration != null && <small>{formatOffset(duration - lane.start)}</small>}
            <time dateTime={e.occurred_at}>{formatClock(e.occurred_at)}</time><ChevronRight size={13} /></summary>
          <div className="trace-detail">
            <code>{[e.actor, e.kind, e.step_id, e.branch_id, e.role_label].filter(Boolean).join(' · ')}</code>
            {e.thinking_duration_ms != null && e.thinking && <span>{durationLabel(e.thinking_duration_ms)}</span>}
            {e.thinking && <p>{e.thinking}</p>}
            {e.tool_args && <pre>{JSON.stringify(e.tool_args, null, 2)}</pre>}
            {e.path && <code>{e.path} {e.additions != null && `+${e.additions}`} {e.deletions != null && `−${e.deletions}`}</code>}
            {transport && files.map(file => <Report key={file.sha256} file={file} transport={transport} />)}
          </div>
        </details>
        {summary && !start && summary !== title && summary !== e.thinking && <p className="trace-summary">{summary}</p>}
        {e.equipment?.map(ref => <small key={ref.kind + ref.slug}>{ref.kind.toUpperCase()} · {ref.slug}</small>)}
        {alerts.has(e.kind) && e.gate_id && transport && gates.some(g => g.id === e.gate_id && g.state === 'open' && g.task_id === item.id) && <ProbeActions gate={e.gate_id} transport={transport} />}
        {(start || alert) && target && onTerminal && <button className="trace-terminal" onClick={() => onTerminal(target)}><SquareTerminal size={13} />打开终端</button>}
      </li>
    })}</ol>
  </section>
}
