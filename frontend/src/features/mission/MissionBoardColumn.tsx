/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionBoardColumn.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** spec-lib-25-kanban: one vertical 320 column; 已经结束 nests 已完成 + 已归档 fold. */
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { GripVertical } from 'lucide-react'
import { PivotMark } from '../../ui/primitives'
import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { MissionCard } from './MissionCard'
import type { BucketSection, ColumnSection, MissionBoardColumnId } from './missionProjection'
import { AnimatePresence, motion, useReduceMotion } from './boardMotion'

const COMPLETED_RENDER_LIMIT = 20

export interface MissionBoardColumnProps {
  readonly section: ColumnSection | BucketSection
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly archiveOpen?: boolean
  readonly onToggleArchive?: () => void
  readonly focused?: boolean
  readonly dragging?: boolean
  readonly dropTarget?: boolean
  readonly onGripPointerDown?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripPointerMove?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripPointerUp?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripKeyDown?: (event: ReactKeyboardEvent<HTMLButtonElement>) => void
  readonly onGripFocus?: () => void
  readonly onRunAction: (item: WorkItemDto, action: CardAction, text?: string) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly onEnterWalker?: (item: WorkItemDto) => void
}

function CardStack({ items, gates, connected, onRunAction, onOpenDetail, onEnterWalker }: {
  readonly items: readonly WorkItemDto[]
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly onRunAction: (item: WorkItemDto, action: CardAction, text?: string) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly onEnterWalker?: (item: WorkItemDto) => void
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
            onRunAction={(action, text) => onRunAction(item, action, text)}
            onOpenDetail={onOpenDetail}
            onEnterWalker={onEnterWalker}
          />
        ))}
      </AnimatePresence>
    </div>
  )
}

function asColumnSection(section: ColumnSection | BucketSection): ColumnSection {
  if ('id' in section) return section
  const id: MissionBoardColumnId = section.bucket === 'running' ? 'running' : section.bucket === 'attention' ? 'attention' : 'ended'
  return {
    id, bucket: section.bucket, title: section.title,
    count: section.items.length, items: section.items,
    archived: { bucket: 'archived', title: '已归档', items: [] },
  }
}

export function MissionBoardColumn({
  section: rawSection, gates, connected, archiveOpen = false, onToggleArchive,
  focused = false, dragging = false, dropTarget = false,
  onGripPointerDown, onGripPointerMove, onGripPointerUp, onGripKeyDown, onGripFocus,
  onRunAction, onOpenDetail, onEnterWalker,
}: MissionBoardColumnProps) {
  const section = asColumnSection(rawSection)
  const ordered = [...section.items].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
  // Only the finished group is capped; archived outcomes are few and must stay countable.
  const visible = section.id === 'ended' ? ordered.slice(0, COMPLETED_RENDER_LIMIT) : ordered
  const hidden = ordered.length - visible.length
  const ended = section.id === 'ended'
  const archived = ended ? [...section.archived.items].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()) : []
  const empty = section.count === 0
  const stack = { gates, connected, onRunAction, onOpenDetail, onEnterWalker }
  return (
    <section
      className={`col${empty ? ' is-empty' : ''}${dragging ? ' is-dragging' : ''}${dropTarget ? ' is-drop-target' : ''}`}
      data-mission-section={section.bucket}
      aria-label={`${section.title} · ${section.count} 项任务`}
      data-mission-column={section.id}
    >
      <header className="col__head">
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
          <GripVertical size={14} aria-hidden="true" />
        </button>
        <span className="col__title">{section.title}</span>
        <span className="col__count" data-mission-column-count={section.id}>{section.count}</span>
      </header>
      <motion.div className="col__scroll" layoutScroll>
        {ended && !empty ? <div className="col__group-label" data-mission-completed-group>已完成</div> : null}
        {!empty ? <CardStack items={visible} {...stack} /> : null}
        {hidden > 0 ? <p className="col__more">还有 {hidden} 条已完成任务</p> : null}
        {ended && visible.length === 0 && !empty ? <p className="col__group-empty" data-mission-completed-empty>暂无已完成</p> : null}
        {empty ? <p className="col__hint" data-mission-empty-column={section.id}><span className="col__hint-mark"><PivotMark /></span>此列暂无任务</p> : null}
        {ended ? (
          <div className="col__archive" data-mission-archive-fold>
            <button type="button" className="archive-fold" aria-expanded={archiveOpen} onClick={onToggleArchive}>
              <span>已归档 {section.archived.items.length}</span>
              <em>{archiveOpen ? '收起' : '展开'}</em>
            </button>
            {archiveOpen ? <div className="archive-fold__body"><CardStack items={archived} {...stack} /></div> : null}
          </div>
        ) : null}
      </motion.div>
    </section>
  )
}
