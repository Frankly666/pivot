import { CircleDashed, Cpu, Radio, Server, Unplug } from 'lucide-react'
import type { ConsoleState } from '../../lib/store'
import type { ShellChrome } from '../../registry/types'
import { WORKER_CLASSES } from '../settings/executorCatalog'
import { nodeIssue, reportsAdapter } from '../settings/workerReadiness'
import './desktop-status.css'

// Match the executor settings page. Cloud counts only nodes that also
// reported a supported adapter. A registration timestamp alone is insufficient.
export function onlineWorkerCount(workers: ConsoleState['workers'], now: number, cloud: boolean) {
  return workers.filter(worker => !nodeIssue(worker, now) &&
    (!cloud || WORKER_CLASSES.some(id => reportsAdapter(worker, id)))).length
}

interface DesktopStatusBarProps {
  readonly view: Pick<ConsoleState, 'connected' | 'initialSnapshot' | 'activityResyncing' | 'paused'>
  readonly onlineWorkers?: number
  readonly model?: string | null
  readonly onOpenSettingsPane?: ShellChrome['onOpenSettingsPane']
}

export function DesktopStatusBar({ view, onlineWorkers, model, onOpenSettingsPane }: DesktopStatusBarProps) {
  const loading = view.initialSnapshot === 'loading'
  const offline = !loading && !view.connected
  const ready = !loading && view.connected && !view.activityResyncing
  const connection = loading ? '正在连接' : offline ? '连接已断开' : ready ? '已连接' : '正在同步'
  const Signal = offline ? Unplug : ready ? Radio : CircleDashed
  const modelLabel = model === undefined ? '暂不可用' : model?.trim() || '未设置'
  const workerLabel = onlineWorkers === undefined ? 'Worker 状态未知' : `${onlineWorkers} 个 Worker 在线`
  const Item = onOpenSettingsPane ? 'button' : 'span'
  const action = onOpenSettingsPane ? { type: 'button' as const, onClick: () => onOpenSettingsPane('executors') } : {}
  const hint = onOpenSettingsPane ? ' · 打开执行器与模型设置' : ''

  return (
    <footer className="desktop-status" aria-label="工作台状态">
      <span role="status" className="desktop-status__connection" data-offline={offline} title="控制面连接">
        <Signal size={14} aria-hidden="true" />
        {connection}
        {ready && view.paused && <span>已暂停接收新任务</span>}
      </span>
      {ready && <>
        <Item {...action} className="desktop-status__item" title={workerLabel + hint}>
          <Server size={13} aria-hidden="true" />
          {workerLabel}
        </Item>
        <Item {...action} className="desktop-status__item desktop-status__model" title={`主脑默认模型 ${modelLabel}${hint}`}>
          <Cpu size={13} aria-hidden="true" />
          主脑默认模型
          <bdi>{modelLabel}</bdi>
        </Item>
      </>}
    </footer>
  )
}
