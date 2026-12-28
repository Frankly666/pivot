import { Check, Copy } from 'lucide-react'
import type { TaskEventDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { eventLabel, formatClock } from '../../lib/labels'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import {
  canOpenWorkspace, executorName, isActiveWalker, shortJobId, terminalTarget,
  walkerParentLabel, walkerTitle, workerActivity, workerKey, workerState,
} from './terminalTarget'

export function JobActivity({ events, walker }: { events: readonly TaskEventDto[]; walker: WalkerDto }) {
  const rows = workerActivity(events, walker)
  if (!rows.length) return null
  return (
    <section data-terminal-activity="" aria-label="本作业执行记录">
      <h4>最近动态</h4>
      {rows.slice(-4).reverse().map((event) => (
        <div key={event.id}>
          <time dateTime={event.occurred_at}>{formatClock(event.occurred_at)}</time>
          <span>{event.summary.trim() || eventLabel(event.kind)}</span>
        </div>
      ))}
      {rows.length > 4 && <p className="terminal-detail-hint">仅展示最近 4 条，完整记录见流程线。</p>}
    </section>
  )
}

export function TerminalHelp({ row, item }: { row: WalkerDto; item: WorkItemDto }) {
  if (!canOpenWorkspace(row)) return <p>{row.reason || '当前作业暂不支持交互接入。'}</p>
  if (isActiveWalker(row)) return <p>当前命令行不支持实时接入，这里展示实时执行记录。</p>
  if (terminalTarget(item, row, 'resume')) {
    return <p>{row.access === 'readonly'
      ? '可直接恢复该作业的只读 Claude Code 会话，继续查看或追问。'
      : '可直接恢复该作业的 Claude Code 原会话。'}</p>
  }
  if (row.executor !== 'claude-code') return <p>{executorName(row)} 暂不支持恢复原对话。</p>
  if (row.readonly_only && row.access !== 'readonly') return <p>当前任务权限不支持恢复原对话。</p>
  return <p>仅能尝试恢复当前轮次已正常结束的 Claude Code 对话。</p>
}

export function TakeoverSessionCard({
  item, row, peers, selected, busy, canConnect, onSelect, onOpenResume,
}: {
  readonly item: WorkItemDto
  readonly row: WalkerDto
  readonly peers: readonly WalkerDto[]
  readonly selected: boolean
  readonly busy: boolean
  readonly canConnect: boolean
  readonly onSelect: (key: string) => void
  readonly onOpenResume: (row: WalkerDto) => void
}) {
  const key = workerKey(row)
  const title = walkerTitle(row)
  const node = row.worker_name || row.worker_id || ''
  const distinctNodes = new Set(peers.map(entry => entry.worker_id).filter(Boolean)).size
  const nodeLabel = !node || title === node ? '' : node === 'worker-local' ? (distinctNodes > 1 ? '本机' : '') : node
  const parent = walkerParentLabel(row, peers)
  const resumable = !!terminalTarget(item, row, 'resume')
  const activeRow = isActiveWalker(row)
  const offline = row.reason === '执行节点离线'
  const meta = [
    `第 ${row.iteration} 轮`,
    workerState(row),
    ...(nodeLabel ? [nodeLabel] : []),
  ].join(' · ')
  return (
    <div
      className={`terminal-session-card${selected ? ' is-selected' : ''}`}
      data-terminal-worker=""
      data-selectable={canOpenWorkspace(row)}
      data-state={row.state}
    >
      <button
        type="button"
        className="terminal-session-main"
        aria-pressed={selected}
        disabled={busy}
        title={`${title} · #${shortJobId(row.job_id)}`}
        onClick={() => onSelect(key)}
      >
        <span className="terminal-agent-tile" title={executorName(row)} aria-label={executorName(row)} role="img">
          <SuperAgentMark size={20} strokeWidth={1.9} />
        </span>
        <span className="terminal-session-copy">
          <span className="terminal-session-title-row">
            <strong>{title}</strong>
            <span className={`terminal-state-dot is-${row.state}`} aria-hidden="true" />
          </span>
          <small className="terminal-meta-line">{meta}</small>
          {parent && <small className="terminal-meta-line terminal-parent-line">接力自：{parent}</small>}
        </span>
      </button>
      {resumable ? (
        <button
          type="button"
          className="terminal-resume terminal-open-btn"
          data-terminal-action="resume"
          disabled={!canConnect}
          onClick={() => onOpenResume(row)}
        >
          打开会话
        </button>
      ) : activeRow && !canOpenWorkspace(row) ? (
        <span className="terminal-pill">运行中</span>
      ) : offline ? (
        <span className="terminal-pill">离线</span>
      ) : null}
    </div>
  )
}

export function CopyPathButton({ path, copied, onCopy }: { path: string; copied: boolean; onCopy: (path: string) => void }) {
  return (
    <button
      type="button"
      className="terminal-copy terminal-ghost-btn"
      title={path}
      aria-label={`${copied ? '已复制工作区路径' : '复制工作区路径'}，${path}`}
      onClick={() => onCopy(path)}
    >
      <span>{copied ? '已复制路径' : '复制路径'}</span>
      {copied ? <Check size={13} aria-hidden /> : <Copy size={13} aria-hidden />}
    </button>
  )
}
