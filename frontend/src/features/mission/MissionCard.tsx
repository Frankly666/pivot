import { useId } from 'react'
import { displaySummary } from './summaryText'
/* SA-41 · board card = Multica board-card.tsx BoardCardContent contour, full source copy.
 * /workspace/multica/packages/views/issues/components/board-card.tsx:
 *   row 1 `flex items-center justify-between gap-2`: PriorityIcon + identifier (text-caption
 *     tabular-nums text-muted-foreground) left, activity/status chip right;
 *   row 2 `mt-1 text-body font-medium leading-snug line-clamp-2` bold title;
 *   row 3 `mt-1 text-caption text-muted-foreground line-clamp-1` description preview;
 *   meta row `mt-2 flex items-center justify-between gap-2`: assignee avatar/name left,
 *     relative time right; `group-data-[peeked]/card:ring-2 ring-brand/50` selected ring.
 * PriorityIcon from packages/views/issues/components/priority-icon.tsx (three-bar frame).
 * Pivot kernel: status = statusOf(item, gate); id = WorkItemDto.id; goal = title;
 *   summary = kernel blocker / latest_result / next_action; updated_at → relative time.
 *   The priority picker is independent of the title/detail action.
 */
import { ArrowUpRight, CircleCheck, Clock3, Hourglass, Eye, Folder, MessageCircle, Monitor } from 'lucide-react'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { statusOf, statusWord, StatusIcon } from '../../ui/StatusIcon'
import { SummaryMarkdown } from '../../lib/markdown'
import { boardGate, isApproval } from './boardTracks'
import { TaskPriorityEditor } from './PriorityPicker'
import type { ConsoleDispatch } from '../../registry/types'

export interface MissionCardProps {
  readonly desktop?: boolean
  readonly onPriority?: ConsoleDispatch['setTaskPriority']
  readonly item: WorkItemDto
  readonly gates: readonly GateDto[]
  readonly connected?: boolean
  /** SA-33: this card is the one shown in the side peek → brand selection ring (snap, no fade). */
  readonly peeked?: boolean
  readonly onOpenDetail: (item: WorkItemDto) => void
}

/** Balanced two-line body copy: split only at whitespace or punctuation, never inside a Latin word. */
export function twoLines(text: string): readonly string[] {
  const clean = text.replace(/\s+/g, ' ').trim()
  if (clean.length <= 26) return [clean]
  const cut = Math.floor(clean.length / 2)
  // Candidate boundaries: whitespace / punctuation, plus CJK character edges (CJK can wrap normally).
  const boundaries: number[] = []
  for (let index = 0; index < clean.length; index += 1) {
    const char = clean[index]
    if (/\s|[.,;:!?，。；、！？：·)）\]】]/u.test(char)) boundaries.push(index)
    else if (/[㐀-鿿぀-ヿ]/u.test(char)) boundaries.push(index)
  }
  if (boundaries.length === 0) return [clean]
  // Prefer the boundary closest to the middle; split AFTER that character.
  let split = boundaries.reduce((best, index) => Math.abs(index - cut) < Math.abs(best - cut) ? index : best, boundaries[0]) + 1
  // Keep both lines readable; never orphan a single character.
  split = Math.max(2, Math.min(clean.length - 2, split))
  const first = clean.slice(0, split).trim()
  const second = clean.slice(split).trim()
  return second ? [first, second] : [clean]
}

export { PriorityIcon } from './PriorityPicker'

const accessSources = {
  readonly: { label: '只读任务', icon: Eye },
  worktree: { label: '工作区任务', icon: Folder },
  external: { label: '外部操作', icon: ArrowUpRight },
}

function cardSource(item: WorkItemDto, gate?: GateDto) {
  if (gate?.task_id === null) return { label: '会话澄清', icon: MessageCircle, kind: '' }
  const job = item.active_job
  if (!job?.worker_name) return { ...accessSources[item.access], kind: '任务权限' }
  // The ledger can project the most recent job when none is active.
  const kind = item.state === 'working' && job.job_state === 'leased' ? '执行节点'
    : ['done', 'failed', 'dead'].includes(job.job_state) ? '最近节点' : '关联节点'
  return { label: job.worker_name, icon: Monitor, kind }
}

const updateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short', hour12: false })

/** Multica `useTimeAgo` shape for a kernel ISO timestamp. */
export function relativeTime(iso: string, now: number): string {
  const stamp = new Date(iso).getTime()
  if (!Number.isFinite(stamp)) return ''
  const minutes = Math.max(0, Math.round((now - stamp) / 60000))
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.round(hours / 24)
  return `${days} 天前`
}

export function MissionCard({ desktop, item, gates, connected = true, onOpenDetail, onPriority, peeked = false }: MissionCardProps) {
  const gate = boardGate(item, gates)
  const status = gate?.kind ?? statusOf(item)
  const pendingApproval = status === 'approval' && !isApproval(item, gate)
  const statusText = pendingApproval ? '审批待同步' : status === 'approval' ? '待审批'
    : status === 'clarify' ? '待答复' : status === 'review' ? '待验收'
    : status === 'running' && item.state === 'queued' ? '排队中'
    : status === 'running' && item.state === 'waiting' ? '等待中' : status === 'running' ? '执行中' : statusWord(status)
  const detailHint = connected && desktop && (isApproval(item, gate) ? '查看请求' : status === 'clarify' ? '答复' : '')
  const question = typeof gate?.payload.question === 'string' ? gate.payload.question : ''
  const result = item.progress_summary || item.latest_result
  const context = status === 'approval' ? question || item.blocker || '请核对执行范围和操作权限'
    : status === 'clarify' ? question || item.blocker || '请打开任务补充说明'
    : status === 'review' ? item.latest_result || '请核对任务结果'
    : status === 'failed' || status === 'cancelled' ? item.blocker || item.latest_result
    : status === 'done' ? item.latest_result || item.progress_summary
    : item.blocker || result
  const fallback = !connected ? '重新连接后可查看最新进度'
    : item.state === 'queued' ? '等待执行节点领取'
    : item.state === 'working' ? '正在执行任务，等待最新进度'
    : item.state === 'waiting' ? '等待下一步处理'
    : '查看任务记录'
  const summary = displaySummary(context || item.next_action || fallback)
  const summaryId = useId()
  const next = !connected ? '' : pendingApproval ? '刷新任务详情，核对审批状态'
    : item.next_action && item.next_action !== context && context ? displaySummary(item.next_action) : ''
  const { label, kind, icon: SourceIcon } = cardSource(item, gate)
  const source = kind ? `${kind}：${label} · 插件：${item.plugin}` : `${label} · ${item.plugin}`
  const age = relativeTime(item.updated_at, Date.now())
  const updated = age ? `更新于 ${updateFormat.format(new Date(item.updated_at))}` : undefined
  const activityLabel = connected ? statusText : `上次同步：${statusText}`
  return (
    <article className="card" data-mission-state={status === 'running' ? item.state : status} data-gate-kind={gate?.kind} data-mission-card-id={item.id} data-mission-card-state={item.state} data-peeked={peeked ? 'true' : undefined} data-mission-card-connected={connected} tabIndex={-1} title={!connected ? '显示上次同步的任务记录' : undefined} onClick={(event) => {
      if ((event.target as Element).closest('.priority-field, .priority-failure')) return
      if (event.detail) event.currentTarget.focus({ preventScroll: true })
      onOpenDetail(item)
    }} onKeyDown={(event) => {
      if ((event.key === 'Enter' || event.key === ' ') && event.target === event.currentTarget) { event.preventDefault(); onOpenDetail(item) }
    }}>
      {/* board-card.tsx BoardCardContent: information rows only (status / identifier / title / preview / meta). */}
      <div className="card__host">
        <div className="card__underlay">
          {/* Row 1: priority + identifier (left), agent activity / status signal (right).
           * The identifier is NOT rendered: donor `issue.identifier` is a MUL-123 product
           * number (board-card.tsx:216) and Pivot has none, so `WorkItemDto.id` (tsk_…)
           * must not stand in for it. */}
          <div className="card__head">
            <TaskPriorityEditor desktop={desktop} item={item} connected={connected} save={onPriority} />
            <span className="card__activity" aria-label={activityLabel} title={activityLabel}>
              {!connected ? <Clock3 className="status-icon" data-status="stale" size={14} aria-hidden />
                : status === 'running' && item.state === 'queued' ? <Clock3 className="status-icon" data-status="queued" size={14} aria-hidden />
                : status === 'running' && item.state === 'waiting' ? <Hourglass className="status-icon" data-status="waiting" size={14} aria-hidden />
                : status === 'done' ? <CircleCheck className="status-icon" data-status="done" size={14} aria-hidden /> : <StatusIcon kind={status} />}
              <span className="card__activity-word">{statusText}</span>
            </span>
          </div>
          {/* Row 2: bold title. */}
          <button type="button" className="card__goal" title={item.goal} aria-label={`查看任务：${item.goal}`} aria-describedby={summaryId}>{item.goal}</button>
          {/* Row 3: description preview (one line in vendor; Pivot keeps its 2-line clamped summary). */}
          <div className="card__body" id={summaryId} title={summary}><SummaryMarkdown text={summary} className="card__line" /></div>
          {next && <p className="board-next" title={next}>下一步 · {next}</p>}
          {/* Meta row: job source or scope left, last card update right. */}
          <div className="card__meta">
            <span className="card__meta-source">
              {detailHint ? <span className="board-detail-hint" title={source}>{detailHint}<ArrowUpRight size={13} aria-hidden /></span> :
              <span className="card__assignee" title={source}>
                <span className="card__avatar" aria-hidden="true"><SourceIcon size={14} /></span>
                {kind && <span className="sr-only">{kind}：</span>}
                <span className="card__agent-name">{label}</span>
              </span>}
            </span>
            <time className="card__time" dateTime={item.updated_at} title={updated} aria-label={updated}>{age ? <Clock3 size={13} aria-hidden="true" /> : null}{age}</time>
          </div>
        </div>
      </div>
    </article>
  )
}
