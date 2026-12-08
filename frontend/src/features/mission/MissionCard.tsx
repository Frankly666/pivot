/* SA-38 · board card = Multica BoardCardContent info shell only.
 * Vendor copy: /workspace/pivot-review/multica-side-peek/vendor/packages/views/issues/components/board-card.tsx
 *   (BoardCardContent: row 1 priority + identifier, row 2 title `text-body font-medium`,
 *   row 3 `text-caption text-muted-foreground` description preview, chip/meta rows),
 *   tokens: vendor/packages/ui/styles/tokens.css, theme-variables.css.
 * Kernel actions (进入工作机 / 补充说明 / quick followup / CardSheet) now live in the
 * right task peek: MissionTaskModal.tsx. Card click → open peek is the only interaction.
 */
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { statusOf, statusWord, StatusIcon } from '../../ui/StatusIcon'
import { SummaryMarkdown } from '../../lib/markdown'
import { cardLayout, cardPresenceMotion, motion, useReduceMotion } from './boardMotion'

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

export function MissionCard({ item, gates, connected = true, onOpenDetail, peeked = false }: MissionCardProps) {
  const reduce = useReduceMotion()
  const gate = gates.find((candidate) => candidate.task_id === item.id && candidate.state === 'open')
  const status = statusOf(item, gate)
  const summary = gate?.kind === 'clarify'
    ? String(gate.payload.question ?? '')
    : gate?.kind === 'approval'
      ? item.blocker || item.next_action || ''
      : gate?.kind === 'review'
        ? item.latest_result || ''
        : item.state === 'waiting' || item.state === 'failed'
          ? item.blocker || item.next_action || item.latest_result || ''
          : item.state === 'queued' || item.state === 'working'
            ? item.blocker || item.latest_result || item.next_action || '正在执行任务，等待最新结果'
            : item.latest_result || ''
  const priority = item.priority === 0 ? 'P0' : item.priority === 1 ? 'P1' : null
  return (
    <motion.article className="card" data-mission-card-id={item.id} data-mission-card-state={item.state} data-peeked={peeked ? 'true' : undefined} data-mission-card-connected={connected ? 'true' : undefined} tabIndex={0} aria-label={`查看任务：${item.goal}`} {...cardLayout(item.id, reduce)} {...cardPresenceMotion(reduce)} onClick={() => onOpenDetail(item)} onKeyDown={(event) => {
      if (event.key === 'Enter' && event.target === event.currentTarget) { event.preventDefault(); onOpenDetail(item) }
    }}>
      {/* board-card.tsx BoardCardContent: information rows only (status / identifier / title / preview / meta). */}
      <div className="card__host">
        <div className="card__underlay">
          <div className="card__head">
            <StatusIcon kind={status} />
            <span className="card__state">{statusWord(status)}</span>
            <span className="card__identifier">{item.id}</span>
            {priority ? <span className="card__priority">{priority}</span> : null}
          </div>
          <div className="card__goal" title={item.goal}>{item.goal}</div>
          <div className="card__body" title={summary}><SummaryMarkdown text={summary} className="card__line" /></div>
        </div>
      </div>
    </motion.article>
  )
}
