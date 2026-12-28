import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, Ban, Check, CheckCircle2, CircleX, Clock3, LoaderCircle, Monitor, Pause, Wrench, WifiOff } from 'lucide-react'
import type { TaskEventDto, WorkItemDto } from '../../contracts/api'
import { formatOffset, taskProgress, type ProgressOptions, type ProgressState, type TaskProgress } from './taskFlowModel'
import './taskFlow.css'

const progressIcon: Record<ProgressState, typeof LoaderCircle> = {
  loading: LoaderCircle,
  disconnected: WifiOff,
  unavailable: AlertTriangle,
  waiting: Clock3,
  running: LoaderCircle,
  paused: Pause,
  complete: CheckCircle2,
  failed: CircleX,
  cancelled: Ban,
}

/** Tick just the elapsed text, never the ledger, filter controls or live region. */
export function LiveElapsed({ start }: { readonly start: number }) {
  const [now, tick] = useState(Date.now)
  useEffect(() => {
    tick(Date.now())
    const timer = window.setInterval(() => { if (!document.hidden) tick(Date.now()) }, 1000)
    return () => window.clearInterval(timer)
  }, [start])
  return formatOffset(now - start)
}

export function TaskProgressStrip({ item, events, gates, connected, paused, detailState, now }: ProgressOptions & {
  readonly item: WorkItemDto
  readonly events: readonly TaskEventDto[]
}) {
  const progress = useMemo(() => taskProgress(item, events, { gates, connected, paused, detailState, now }),
    [item, events, gates, connected, paused, detailState, now])
  return <TaskProgressSummary progress={progress} />
}

export function TaskProgressSummary({ progress, active = true }: { readonly progress: TaskProgress; readonly active?: boolean }) {
  const Icon = progressIcon[progress.state]
  const live = active && progress.state === 'running'
  return (
    <div className="task-progress-strip" role="group" aria-label="任务进度" data-progress-state={progress.state} data-live={live || undefined}>
      <div className="task-progress-strip__headline">
        <span className="task-progress-strip__icon" aria-hidden="true"><Icon size={16} /></span>
        <strong role="status">{progress.label}</strong>
        {progress.stage && <span className="task-progress-strip__stage">{progress.stage}</span>}
        {progress.duration && <time className="task-progress-strip__duration">耗时 {live && progress.liveStart != null
          ? <LiveElapsed start={progress.liveStart} /> : progress.duration}</time>}
      </div>
      {progress.action && <p className="task-progress-strip__action">{progress.action}</p>}
      {(progress.node || progress.tool || live) && <div className="task-progress-strip__meta" aria-label="执行上下文">
        {progress.node && <span><Monitor size={16} aria-hidden="true" />{live ? '节点' : '上次节点'} · {progress.node}</span>}
        {progress.tool && <span><Wrench size={16} aria-hidden="true" />工具 · {progress.tool}</span>}
        {live && <span className="task-progress-strip__live" aria-label="正在执行"><i aria-hidden="true" /></span>}
      </div>}
      {progress.result && <p className="task-progress-strip__outcome is-result"><Check size={16} aria-hidden="true" /><span>{progress.result}</span></p>}
      {progress.failure && <p className="task-progress-strip__outcome is-failure"><AlertTriangle size={16} aria-hidden="true" /><span>{progress.failure}</span></p>}
    </div>
  )
}
