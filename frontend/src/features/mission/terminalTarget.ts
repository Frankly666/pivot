import type { TaskEventDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { isHeartbeatEvent } from '../../lib/labels'

export type TerminalMode = 'resume' | 'view' | 'pause'
export interface TerminalTarget {
  readonly job_id: string
  readonly worker_id: string
  readonly mode: TerminalMode
}

// Worker names are neither stable nor unique. Never carry an old choice across
// workers, job attempts, iterations or a change of executor.
export function workerKey(row: WalkerDto) {
  return JSON.stringify([row.job_id, row.worker_id, row.iteration, row.executor])
}

export function isActiveWalker(row: WalkerDto) {
  return ['leased', 'blocked'].includes(row.state)
}

export function canOpenWorkspace(row: WalkerDto) {
  return row.takeover_ready && !!row.worker_id && !!row.job_id &&
    (!row.readonly_only || row.access === 'readonly') &&
    (row.shell_ready !== false || row.resume_ready === true) &&
    ['leased', 'blocked', 'done', 'failed', 'cancelled'].includes(row.state)
}

/** Keep only real Agent runs: active workers, openable sessions, or completed runs with a workspace. */
export function isAgentSession(row: WalkerDto) {
  if (row.state === 'dead' || !row.worker_id || !row.executor) return false
  if (isActiveWalker(row)) return true
  if (row.resume_ready === true || canOpenWorkspace(row)) return true
  return row.state === 'done' && !!row.workspace_path
}

// POST is still authoritative: the Worker alone can check its CLI record.
// Selecting a node, including a running CLI, never starts a terminal.
export function terminalTarget(item: WorkItemDto, row: WalkerDto, mode: TerminalMode): TerminalTarget | null {
  if (!canOpenWorkspace(row) || !row.worker_id) return null
  if (mode === 'resume') {
    if (row.resume_ready === true) return { mode, job_id: row.job_id, worker_id: row.worker_id }
    if (row.resume_ready === false) return null
    if (item.state === 'cancelled' || item.access !== 'worktree' || item.iteration !== row.iteration ||
      row.executor !== 'claude-code' || row.readonly_only || row.access !== 'worktree' || row.state !== 'done') return null
  }
  if (mode !== 'resume' && row.shell_ready === false) return null
  if (mode === 'pause' && !['leased', 'blocked'].includes(row.state)) return null
  return { mode, job_id: row.job_id, worker_id: row.worker_id }
}

export function workerActivity(events: readonly TaskEventDto[], row: WalkerDto) {
  if (!row.job_id || !row.worker_id) return []
  return events.filter(event => event.job_id === row.job_id && !isHeartbeatEvent(event.kind) &&
    (!event.actor?.startsWith('wrk_') || event.actor === row.worker_id))
}

export function executorName(row: WalkerDto) {
  if (row.executor === 'claude-code') return 'Claude Code'
  if (row.executor === 'codex') return 'Codex'
  if (row.executor === 'pi') return 'Pi'
  if (row.executor === 'cursor') return 'Cursor CLI'
  return row.executor || '未标明执行器'
}

export function workerState(row: WalkerDto) {
  const labels: Record<string, string> = {
    leased: '执行中', blocked: '已阻塞', done: '已结束', failed: '已失败', cancelled: '已取消', dead: '已替代',
  }
  return labels[row.state] ?? '暂不可用'
}

export function shortJobId(jobId: string) {
  return jobId.replace(/^job_/, '').slice(0, 6)
}

export function walkerTitle(row: WalkerDto) {
  const role = row.role_label?.trim()
  if (role && role !== '执行' && role !== row.worker_name) return role
  const step = row.step_id?.trim()
  if (step && step !== 'step' && step !== 'initial') return step
  return row.worker_name || row.worker_id || '未分配工作机'
}

export function walkerParentLabel(row: WalkerDto, rows: readonly WalkerDto[]) {
  const parents = row.parent_job_ids ?? []
  if (!parents.length) return ''
  const byId = new Map(rows.map(entry => [entry.job_id, walkerTitle(entry)]))
  return parents.map(id => byId.get(id) ?? `#${shortJobId(id)}`).join('、')
}
