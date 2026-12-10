/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionBoardColumn.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** One vertical 280 column (进行中 / 待你处理 / 已归档). 已完成 lives in BoardArchiveFold below the board. */
import { useRef, type KeyboardEvent as ReactKeyboardEvent, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { MoreHorizontal, Plus } from 'lucide-react'
import { PivotMark } from '../../ui/primitives'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { MissionCard } from './MissionCard'
import { StatusIcon } from '../../vendor/multica/product/status-icon'
import type { BoardArchive, BucketSection, ColumnSection, MissionBoardColumnId } from './missionProjection'
import { AnimatePresence, motion, useReduceMotion } from './boardMotion'
import { requestGlobalDispatch } from './globalDispatch'

const COMPLETED_RENDER_LIMIT = 20

/** Column → Multica built-in status key, so the column head shows the donor StatusIcon glyph
 * (status-heading.tsx:20). The donor's unstarted → started → done glyphs:
 * 已归档 = backlog (dotted ring, BacklogIcon), 待你处理 = todo (hollow ring, TodoIcon) — unchanged —,
 * 进行中 = in_progress (half-filled, InProgressIcon), 已完成 = done (check, DoneIcon).
 * SA-84 #3: the new Todo column uses the same `todo` glyph; 待你处理's key is NOT renamed. */
const COLUMN_STATUS_KEY: Readonly<Record<MissionBoardColumnId, string>> = {
  todo: 'todo',
  running: 'in_progress',
  attention: 'todo',
  archived: 'backlog',
  completed: 'done',
}

/** Tap-vs-drag threshold on the column head. Copied from Multica
 * packages/views/editor/hooks/use-drag-to-scroll.ts (MUL-4908): 4–6px, 5 in the middle —
 * past the jitter of a real click, well under a deliberate drag. */
const HEAD_DRAG_THRESHOLD_PX = 5

/** One pointer press inside the column head. `dragged` latches: once the pointer travels
 * past the threshold the gesture is a drag for good and releasing must not toggle. */
type HeadGesture = {
  readonly pointerId: number
  readonly startX: number
  readonly startY: number
  dragged: boolean
}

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
  /** Folded to the column head: the card list is not rendered. Only 已归档 uses it. */
  readonly collapsed?: boolean
  /** Given → the head toggles the fold on a click that was not a drag. */
  readonly onToggleCollapsed?: () => void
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
  const id: MissionBoardColumnId = section.bucket === 'running' ? 'running'
    : section.bucket === 'archived' ? 'archived'
      : section.bucket === 'completed' ? 'completed' : 'attention'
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
  collapsed = false, onToggleCollapsed,
  onOpenDetail, peekedId = null,
}: MissionBoardColumnProps) {
  const section = asColumnSection(rawSection)
  const ordered = [...section.items].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
  const empty = section.count === 0
  const stack = { gates, connected, onOpenDetail, peekedId }
  // Tap-vs-drag on the head (dot / title / count). The grip itself still owns the column
  // reorder drag; these handlers only watch the same pointer events to tell a click from
  // that drag. Refs, not state: a drag re-renders at pointermove rate.
  const gestureRef = useRef<HeadGesture | null>(null)
  const draggedRef = useRef(false)
  const onHeadingPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    draggedRef.current = false
    // Secondary buttons open the context menu; they are neither a tap nor a drag.
    if (event.pointerType === 'mouse' && event.button !== 0) return
    gestureRef.current = { pointerId: event.pointerId, startX: event.clientX, startY: event.clientY, dragged: false }
  }
  const onHeadingPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const gesture = gestureRef.current
    if (!gesture || gesture.pointerId !== event.pointerId) return
    if (Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY) > HEAD_DRAG_THRESHOLD_PX) gesture.dragged = true
  }
  const onHeadingPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    const gesture = gestureRef.current
    gestureRef.current = null
    if (!gesture || gesture.pointerId !== event.pointerId) return
    // The click that follows this pointerup reads the verdict.
    draggedRef.current = gesture.dragged
  }
  const onHeadingPointerCancel = () => { gestureRef.current = null }
  const onHeadingClick = (event: ReactMouseEvent<HTMLDivElement>) => {
    const dragged = draggedRef.current
    draggedRef.current = false
    // detail 0 = keyboard activation of the focused grip (Enter / Space): no pointer gesture
    // preceded it, so the last pointer verdict must not swallow it.
    if (!onToggleCollapsed || (dragged && event.detail !== 0)) return
    onToggleCollapsed()
  }
  return (
    <section
      className={`col${empty ? ' is-empty' : ''}${dragging ? ' is-dragging' : ''}${dropTarget ? ' is-drop-target' : ''}`}
      data-mission-section={section.bucket}
      aria-label={`${section.title} · ${section.count} 项任务`}
      data-mission-column={section.id}
      data-collapsed={collapsed ? 'true' : undefined}
    >
      {/* board-column.tsx: mb-2 flex items-center justify-between gap-2 px-1.5;
       * StatusHeading (donor StatusIcon + name) + muted count, then the trailing ... / + icon affordances. */}
      <header className="col__head">
        <div
          className="col__heading gap-2"
          onPointerDown={onToggleCollapsed ? onHeadingPointerDown : undefined}
          onPointerMove={onToggleCollapsed ? onHeadingPointerMove : undefined}
          onPointerUp={onToggleCollapsed ? onHeadingPointerUp : undefined}
          onPointerCancel={onToggleCollapsed ? onHeadingPointerCancel : undefined}
          onClick={onToggleCollapsed ? onHeadingClick : undefined}
        >
          {/* status-heading.tsx:19-23 — `<div class="flex items-center gap-2">` > `<span class="inline-flex
           * items-center gap-1.5 text-caption font-semibold">` [StatusIcon h-3 w-3, label] + count span.
           * So icon→label is gap-1.5 (6px) and label→count is the outer gap-2 (8px); the two gaps are
           * different values, hence the inner label group. text-caption font-semibold are the donor's own
           * classes: they hold this group (and the icon inside it) at 12px / 16px / 600 while the column
           * head container carries the inherited 16px / 24px / 400 body text. */}
          <span className="inline-flex items-center gap-1.5 text-caption font-semibold">
            <button
              type="button"
              className="col__grip"
              data-bucket={section.bucket}
              aria-label={`拖动调整列顺序：${section.title}`}
              title="拖动调整列顺序 · Alt+←/→ 换序 · Esc 取消"
              data-focused={focused ? 'true' : undefined}
              aria-expanded={onToggleCollapsed ? !collapsed : undefined}
              onPointerDown={onGripPointerDown}
              onPointerMove={onGripPointerMove}
              onPointerUp={onGripPointerUp}
              onPointerCancel={onGripPointerUp}
              onKeyDown={onGripKeyDown}
              onFocus={onGripFocus}
            >
              {/* status-heading.tsx:20 `<StatusIcon ... className="h-3 w-3" />`. The ported utility
               * layer has size-3 (= h-3 w-3, calc(var(--spacing) * 3)) but not h-3 / w-3.
               * inheritColor: the port has no text-status-* utilities, so the bucket colour
               * stays on .col__grip[data-bucket] and reaches the glyph through currentColor. */}
              <StatusIcon status={COLUMN_STATUS_KEY[section.id]} className="size-3 shrink-0" inheritColor />
            </button>
            <span className="col__title">{section.title}</span>
          </span>
          <span className="col__count" data-mission-column-count={section.id}>{section.count}</span>
        </div>
        <div className="col__affordances">
          <button type="button" className="col__icon-btn" aria-label="更多操作" title="更多操作"><MoreHorizontal size={14} /></button>
          {/* board-column.tsx:306 `{onCreateIssue && !archived && (` — the archived column has no new-task +. */}
          {section.id !== 'archived' ? <button type="button" className="col__icon-btn" aria-label="新建任务" title="新建任务" onClick={() => requestGlobalDispatch()}><Plus size={14} /></button> : null}
        </div>
      </header>
      {/* Folded: the head alone is rendered; the card list is not mounted. */}
      {collapsed ? null : (
        <motion.div className="col__scroll" layoutScroll>
          {ordered.length > 0 ? <CardStack items={ordered} {...stack} /> : null}
          {empty ? (
            section.id === 'todo' ? (
              /* board-column.tsx:451-454 — the donor's empty column: `py-8 text-center text-caption
               * text-muted-foreground` + locales/zh-Hans/issues.json board.empty_column. */
              <p className="py-8 text-center text-caption text-muted-foreground" data-mission-empty-column={section.id} data-mc="board-empty-column">无任务</p>
            ) : <p className="col__hint" data-mission-empty-column={section.id}><span className="col__hint-mark"><PivotMark /></span>此列暂无任务</p>
          ) : null}
        </motion.div>
      )}
    </section>
  )
}

function byUpdatedDesc(a: WorkItemDto, b: WorkItemDto): number {
  return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
}

/** Board-level fold under the columns. Collapsed by default. The 已归档 (failed/cancelled) cards
 * moved into their own board column, so this fold now holds 已完成 only and is titled accordingly.
 * Reuses the existing .archive-fold control; a search that matches history opens it. */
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
  const visibleCompleted = completed.slice(0, COMPLETED_RENDER_LIMIT)
  const hidden = completed.length - visibleCompleted.length
  return (
    <div className="board-archive" data-mission-archive-fold data-archive-open={open ? 'true' : 'false'}>
      <button type="button" className="archive-fold" aria-expanded={open} onClick={onToggle}>
        <span>已完成 {completed.length}</span>
        <em>{open ? '收起' : '展开'}</em>
      </button>
      {open ? (
        <div className="archive-fold__body board-archive__body">
          <div className="board-archive__group" data-mission-completed-group>
            <div className="col__group-label">已完成 {completed.length}</div>
            {visibleCompleted.length > 0 ? <CardStack items={visibleCompleted} {...stack} /> : <p className="col__group-empty" data-mission-completed-empty>暂无已完成</p>}
            {hidden > 0 ? <p className="col__more">还有 {hidden} 条已完成任务</p> : null}
          </div>
        </div>
      ) : null}
    </div>
  )
}
