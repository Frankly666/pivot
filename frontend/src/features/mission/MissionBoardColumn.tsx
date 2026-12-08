/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionBoardColumn.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** One vertical 320 active column (进行中 / 待你处理). History lives in BoardArchiveFold below the board. */
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { MoreHorizontal, Plus } from 'lucide-react'
import { PivotMark } from '../../ui/primitives'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { MissionCard } from './MissionCard'
import type { BoardArchive, BucketSection, ColumnSection, MissionBoardColumnId } from './missionProjection'
import { AnimatePresence, motion, useReduceMotion } from './boardMotion'

const COMPLETED_RENDER_LIMIT = 20

export interface MissionBoardColumnProps {
  readonly section: ColumnSection | BucketSection
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly focused?: boolean
  readonly dragging?: boolean
  readonly dropTarget?: boolean
  readonly onGripPointerDown?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripPointerMove?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripPointerUp?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripKeyDown?: (event: ReactKeyboardEvent<HTMLButtonElement>) => void
  readonly onGripFocus?: () => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly peekedId?: string | null
}

function CardStack({ items, gates, connected, onOpenDetail, peekedId }: {
  readonly items: readonly WorkItemDto[]
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly peekedId?: string | null
}) {
  const reduce = useReduceMotion()
  return (
    <div className="col__list">
      <AnimatePresence mode={reduce ? 'sync' : 'popLayout'} initial={false}>
        {items.map((item) => (
          <MissionCard
            key={item.id}
            item={item}
            gates={gates}
            connected={connected}
            onOpenDetail={onOpenDetail}
            peeked={peekedId === item.id}
          />
        ))}
      </AnimatePresence>
    </div>
  )
}

function asColumnSection(section: ColumnSection | BucketSection): ColumnSection {
  if ('id' in section) return section
  const id: MissionBoardColumnId = section.bucket === 'running' ? 'running' : 'attention'
  return {
    id, bucket: section.bucket, title: section.title,
    count: section.items.length, items: section.items,
    archived: { bucket: 'archived', title: '已归档', items: [] },
  }
}

export function MissionBoardColumn({
  section: rawSection, gates, connected,
  focused = false, dragging = false, dropTarget = false,
  onGripPointerDown, onGripPointerMove, onGripPointerUp, onGripKeyDown, onGripFocus,
  onOpenDetail, peekedId = null,
}: MissionBoardColumnProps) {
  const section = asColumnSection(rawSection)
  const ordered = [...section.items].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
  const empty = section.count === 0
  const stack = { gates, connected, onOpenDetail, peekedId }
  return (
    <section
      className={`col${empty ? ' is-empty' : ''}${dragging ? ' is-dragging' : ''}${dropTarget ? ' is-drop-target' : ''}`}
      data-mission-section={section.bucket}
      aria-label={`${section.title} · ${section.count} 项任务`}
      data-mission-column={section.id}
    >
      {/* board-column.tsx: mb-2 flex items-center justify-between gap-2 px-1.5;
       * StatusHeading (color dot + name) + count pill, then the trailing ... / + icon affordances. */}
      <header className="col__head">
        <div className="col__heading">
          <button
            type="button"
            className="col__grip"
            aria-label={`拖动调整列顺序：${section.title}`}
            title="拖动调整列顺序 · Alt+←/→ 换序 · Esc 取消"
            data-focused={focused ? 'true' : undefined}
            onPointerDown={onGripPointerDown}
            onPointerMove={onGripPointerMove}
            onPointerUp={onGripPointerUp}
            onPointerCancel={onGripPointerUp}
            onKeyDown={onGripKeyDown}
            onFocus={onGripFocus}
          >
            <span className="col__status-dot" data-bucket={section.bucket} aria-hidden="true" />
          </button>
          <span className="col__title">{section.title}</span>
          <span className="col__count" data-mission-column-count={section.id}>{section.count}</span>
        </div>
        <div className="col__affordances">
          <button type="button" className="col__icon-btn" aria-label="更多操作" title="更多操作" disabled><MoreHorizontal size={14} /></button>
          <button type="button" className="col__icon-btn" aria-label="新建任务" title="新建任务" onClick={() => document.querySelector<HTMLTextAreaElement>('.mc-panel__dispatch textarea')?.focus()}><Plus size={14} /></button>
        </div>
      </header>
      <motion.div className="col__scroll" layoutScroll>
        {ordered.length > 0 ? <CardStack items={ordered} {...stack} /> : null}
        {empty ? <p className="col__hint" data-mission-empty-column={section.id}><span className="col__hint-mark"><PivotMark /></span>此列暂无任务</p> : null}
      </motion.div>
    </section>
  )
}

function byUpdatedDesc(a: WorkItemDto, b: WorkItemDto): number {
  return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
}

/** SA-33 (owner locked): board-level archive fold under the two active columns. Collapsed by default.
 * Holds every 已完成 task and the 已归档 (failed/cancelled) outcomes; a search that matches history
 * opens it so filters can surface past tasks. Reuses the existing .archive-fold control. */
export function BoardArchiveFold({ history, open, onToggle, gates, connected, onOpenDetail, peekedId }: {
  readonly history: BoardArchive
  readonly open: boolean
  readonly onToggle: () => void
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly peekedId?: string | null
}) {
  const stack = { gates, connected, onOpenDetail, peekedId }
  const completed = [...history.completed].sort(byUpdatedDesc)
  const archived = [...history.archived].sort(byUpdatedDesc)
  const visibleCompleted = completed.slice(0, COMPLETED_RENDER_LIMIT)
  const hidden = completed.length - visibleCompleted.length
  return (
    <div className="board-archive" data-mission-archive-fold data-archive-open={open ? 'true' : 'false'}>
      <button type="button" className="archive-fold" aria-expanded={open} onClick={onToggle}>
        <span>已归档 {history.count}</span>
        <em>{open ? '收起' : '展开'}</em>
      </button>
      {open ? (
        <div className="archive-fold__body board-archive__body">
          <div className="board-archive__group" data-mission-completed-group>
            <div className="col__group-label">已完成 {completed.length}</div>
            {visibleCompleted.length > 0 ? <CardStack items={visibleCompleted} {...stack} /> : <p className="col__group-empty" data-mission-completed-empty>暂无已完成</p>}
            {hidden > 0 ? <p className="col__more">还有 {hidden} 条已完成任务</p> : null}
          </div>
          <div className="board-archive__group" data-mission-archived-group>
            <div className="col__group-label">已归档 {archived.length}</div>
            {archived.length > 0 ? <CardStack items={archived} {...stack} /> : <p className="col__group-empty">暂无已归档</p>}
          </div>
        </div>
      ) : null}
    </div>
  )
}
