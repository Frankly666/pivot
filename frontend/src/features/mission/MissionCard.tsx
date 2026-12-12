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
 *   Card click → open side peek is the ONLY interaction (SA-38: no kernel action rows).
 */
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { statusOf, statusWord, StatusIcon } from '../../ui/StatusIcon'
import { SummaryMarkdown } from '../../lib/markdown'
import { cardLayout, cardPresenceMotion, motion, useReduceMotion } from './boardMotion'
import { gateForSessionCard } from './sessionGates'

export interface MissionCardProps {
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

/** priority-icon.tsx: three bars, filled count = severity (none = quiet dash). */
export function PriorityIcon({ priority }: { readonly priority: number }) {
  const filled = priority === 0 ? 3 : priority === 1 ? 2 : 1
  const heights = [6, 9, 12]
  return (
    <svg className="card__priority-icon" data-mc="priority-icon" viewBox="0 0 16 16" width="14" height="14" fill="currentColor" aria-hidden="true">
      {heights.map((height, index) => <rect key={index} x={2 + index * 4.25} y={14 - height} width="3.5" height={height} rx="1" opacity={index < filled ? 1 : 0.35} />)}
    </svg>
  )
}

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

export function MissionCard({ item, gates, connected = true, onOpenDetail, peeked = false }: MissionCardProps) {
  const reduce = useReduceMotion()
  // W0 second rework: a session card's status/summary come from ITS OWN gate id,
  // not the first `task_id:null` gate in the snapshot.
  const gate = gateForSessionCard(item, gates)
    ?? gates.find((candidate) => candidate.task_id === item.id && candidate.state === 'open')
  const status = statusOf(item, gate)
  const rawSummary = gate?.kind === 'clarify'
    ? String(gate.payload.question ?? '')
    : gate?.kind === 'approval'
      ? item.blocker || item.next_action || ''
      : gate?.kind === 'review'
        ? item.latest_result || ''
        : item.state === 'waiting' || item.state === 'failed'
          ? item.blocker || item.next_action || item.latest_result || ''
          : item.state === 'queued' || item.state === 'working'
            ? item.blocker || item.latest_result || item.next_action || (item.state === 'queued' ? '等待执行节点领取' : '正在执行任务，等待最新结果')
            : item.latest_result || ''
  const statusText = status === 'running' && item.state === 'queued' ? '排队中'
    : status === 'running' && item.state === 'waiting' ? '待处理' : statusWord(status)
  const priority = item.priority === 0 ? 'P0' : item.priority === 1 ? 'P1' : null
  const agent = item.active_job?.worker_name || (gate?.task_id === null ? '会话澄清' : {
    readonly: '只读任务', worktree: '工作区任务', external: '外部操作',
  }[item.access])
  const initials = /^[a-z0-9]{2}/i.test(agent) ? agent.slice(0, 2).toUpperCase() : Array.from(agent)[0]
  return (
    <motion.article className="card" role="button" data-mission-card-id={item.id} data-mission-card-state={item.state} data-peeked={peeked ? 'true' : undefined} data-mission-card-connected={connected ? 'true' : undefined} tabIndex={0} aria-label={`查看任务：${item.goal}`} {...cardLayout(item.id, reduce)} {...cardPresenceMotion(reduce)} onClick={() => onOpenDetail(item)} onKeyDown={(event) => {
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
            <PriorityIcon priority={item.priority} />
            {priority ? <span className="card__priority">{priority}</span> : null}
            <span className="card__activity" aria-label={statusText}>
              <StatusIcon kind={status} />
              <span className="card__activity-word">{statusText}</span>
            </span>
          </div>
          {/* Row 2: bold title. */}
          <div className="card__goal" title={item.goal}>{item.goal}</div>
          {/* Row 3: description preview (one line in vendor; Pivot keeps its 2-line clamped summary). */}
          <div className="card__body" title={displaySummary(rawSummary)}><SummaryMarkdown text={displaySummary(rawSummary)} className="card__line" /></div>
          {/* Meta row: assignee avatar/name left, relative time right. */}
          <div className="card__meta">
            <span className="card__assignee" title={item.plugin}><span className="card__avatar" aria-hidden="true">{initials}</span><span className="card__agent-name">{agent}</span></span>
            <time className="card__time" dateTime={item.updated_at}>{relativeTime(item.updated_at, Date.now())}</time>
          </div>
        </div>
      </div>
    </motion.article>
  )
}
