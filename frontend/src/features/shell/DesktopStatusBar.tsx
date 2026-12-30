import { Suspense } from 'react'
import { Layers } from 'lucide-react'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import type { ConsoleState } from '../../lib/store'
import { useViews } from '../../registry/plugins'
import type { ShellChrome } from '../../registry/types'
import { EXECUTOR_CATALOG } from '../settings/executorCatalog'
import { nodeIssue, reportsAdapter } from '../settings/workerReadiness'
import './desktop-status.css'

/* jobs.available_executors and the status bar share one 90 second window. */
const HEARTBEAT_WINDOW_MS = 90_000

const AGENT_PRIORITY = ['claude-code', 'codex', 'gemini', 'cursor', 'pi', 'opencode', 'goose'] as const

// Match the executor settings page. Cloud counts only nodes that also
// reported a supported adapter. A registration timestamp alone is insufficient.
export function onlineWorkerCount(workers: ConsoleState['workers'], now: number, cloud: boolean) {
  return workers.filter(worker => !nodeIssue(worker, now) &&
    (!cloud || EXECUTOR_CATALOG.some(entry => reportsAdapter(worker, entry.id)))).length
}

/** Ready official Agent IDs across online nodes, ordered by scheduling priority. */
export function onlineReadyAgents(workers: ConsoleState['workers'], now: number): string[] {
  const ready = workers.filter(worker => !nodeIssue(worker, now))
  if (ready.length === 0) return []
  return AGENT_PRIORITY.filter(id => ready.some(worker => reportsAdapter(worker, id)))
}

/** Nodes that actually reported in the last 90 seconds, even when not ready. */
export function workerHeartbeatCount(workers: ConsoleState['workers'], now: number) {
  return workers.filter(worker => {
    if (worker.revoked) return false
    const elapsed = now - Date.parse(worker.last_seen_at ?? '')
    return Number.isFinite(elapsed) && elapsed >= 0 && elapsed <= HEARTBEAT_WINDOW_MS
  }).length
}

export interface WorkerReadiness {
  readonly known: boolean
  readonly ready: number
  readonly total: number
  /** Undefined when the caller did not observe heartbeat data. */
  readonly heartbeat?: number
}

export type WorkerTone = 'muted' | 'ok' | 'wait' | 'danger'

export function summarizeWorkers(onlineWorkers: number | undefined, workerTotal = 0, workerHeartbeat?: number): WorkerReadiness {
  if (onlineWorkers === undefined) return { known: false, ready: 0, total: 0 }
  return {
    known: true,
    ready: onlineWorkers,
    total: Math.max(workerTotal, onlineWorkers),
    heartbeat: workerHeartbeat === undefined ? undefined : Math.min(workerHeartbeat, Math.max(workerTotal, onlineWorkers)),
  }
}

export function workerReadinessLabel({ known, ready, total }: WorkerReadiness): string {
  if (!known) return 'Worker 状态未知'
  if (total === 0) return '暂无执行节点'
  return `${ready} / ${total} 个节点就绪`
}

export function workerReadinessTone({ known, ready, total, heartbeat }: WorkerReadiness): WorkerTone {
  if (!known || total === 0) return 'muted'
  if (ready >= total) return 'ok'
  if (ready > 0) return 'wait'
  if (heartbeat === undefined || heartbeat > 0) return 'wait'
  return 'danger'
}

export function workerReadinessDetail({ known, ready, total, heartbeat }: WorkerReadiness, hint = ''): string {
  if (!known) return `Worker 状态未知${hint}`
  if (total === 0) return `还没有登记的执行节点${hint}`
  if (ready >= total) return `${ready} 个节点就绪，共 ${total} 个${hint}`
  if (ready > 0) return `${ready} 个节点就绪，共 ${total} 个${hint}`
  if (heartbeat === undefined) return `共 ${total} 个节点，尚未有节点就绪${hint}`
  if (heartbeat > 0) return `${heartbeat} 个节点有心跳上报，但尚未就绪（需上报调度能力与适配器）${hint}`
  return `共 ${total} 个节点，最近 90 秒未收到心跳上报${hint}`
}

interface DesktopStatusBarProps {
  readonly view: Pick<ConsoleState, 'connected' | 'initialSnapshot' | 'activityResyncing' | 'paused'>
  readonly onlineWorkers?: number
  readonly workerTotal?: number
  readonly workerHeartbeat?: number
  readonly readyAgents?: readonly string[]
  readonly model?: string | null
  readonly onOpenSettingsPane?: ShellChrome['onOpenSettingsPane']
}

export function DesktopStatusBar({
  view, onlineWorkers, workerTotal, workerHeartbeat, readyAgents, model, onOpenSettingsPane,
}: DesktopStatusBarProps) {
  const loading = view.initialSnapshot === 'loading'
  const offline = !loading && !view.connected
  const ready = !loading && view.connected && !view.activityResyncing
  const connection = loading ? '正在连接' : offline ? '连接已断开' : ready ? '已连接' : '正在同步'
  const connectionTone = loading ? 'loading' : offline ? 'offline' : ready ? 'ready' : 'resyncing'
  const summary = summarizeWorkers(onlineWorkers, workerTotal, workerHeartbeat)
  const useAgents = readyAgents !== undefined && summary.ready > 0 && readyAgents.length > 0
  const workerLabel = useAgents
    ? `${readyAgents.length} 个 Agent 就绪 · ${summary.ready} 台主机`
    : workerReadinessLabel(summary)
  const workerTone = workerReadinessTone(summary)
  const baseDetail = workerReadinessDetail(summary, onOpenSettingsPane ? ' · 打开执行器与模型设置' : '')
  const workerDetail = useAgents ? `${workerLabel}（${readyAgents.join(' / ')}）${onOpenSettingsPane ? ' · 打开执行器与模型设置' : ''}` : baseDetail
  const showWorkerEntry = summary.known && summary.ready < summary.total
  const modelLabel = model === undefined ? '暂不可用' : model?.trim() || '未设置'
  const Item = onOpenSettingsPane ? 'button' : 'span'
  const action = onOpenSettingsPane ? { type: 'button' as const, onClick: () => onOpenSettingsPane('executors') } : {}
  const hint = onOpenSettingsPane ? ' · 打开执行器与模型设置' : ''
  const { statusBar } = useViews()

  return (
    <footer className="desktop-status" aria-label="工作台状态">
      <span role="status" className="desktop-status__connection" data-state={connectionTone} data-offline={offline} title="控制面连接">
        <span className="desktop-status__dot" aria-hidden="true" />
        {connection}
        {ready && view.paused && <span className="desktop-status__paused">已暂停接收新任务</span>}
      </span>
      {ready && <>
        <Item {...action} className="desktop-status__item desktop-status__workers" data-tone={workerTone}
          title={workerDetail} aria-label={onOpenSettingsPane ? `${workerLabel}，查看执行节点` : workerLabel}>
          <Layers size={12.5} strokeWidth={1.6} aria-hidden="true" />
          <span className="desktop-status__label">{workerLabel}</span>
          {showWorkerEntry && <span className="desktop-status__entry" aria-hidden="true">{onOpenSettingsPane ? '查看' : '未就绪'}</span>}
        </Item>
        <Item {...action} className="desktop-status__item desktop-status__model" title={`主脑默认模型 ${modelLabel}${hint}`}>
          <SuperAgentMark size={13} strokeWidth={2.2} aria-hidden="true" />
          <span className="desktop-status__label">主脑默认模型</span>
          <span dir="auto">{modelLabel}</span>
        </Item>
      </>}
      {statusBar.map(slot => {
        const SlotView = slot.mount
        return (
          <span key={slot.id} className="desktop-status__item" data-status-slot={slot.id} title={slot.title}>
            <Suspense fallback={null}><SlotView connected={view.connected} paused={view.paused} /></Suspense>
          </span>
        )
      })}
    </footer>
  )
}
