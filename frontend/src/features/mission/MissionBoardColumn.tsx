/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionBoardColumn.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** One vertical 280 column (进行中 / 待你处理 / 已归档). 已完成 lives in BoardArchiveFold below the board. */
import { memo, useMemo, useRef, type ReactNode, type KeyboardEvent as ReactKeyboardEvent, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { ChevronDown, Archive, GripVertical, Inbox, CircleDashed, CircleDot, CircleCheck, LoaderCircle } from 'lucide-react'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { MissionCard, type MissionCardProps } from './MissionCard'
import type { BoardArchive, BucketSection, ColumnSection, MissionBoardColumnId } from './missionProjection'
import { boardTrackCount } from './boardTracks'

const COMPLETED_RENDER_LIMIT = 20
const trackGlyph = { todo: CircleDashed, running: LoaderCircle, attention: CircleDot, completed: CircleCheck, archived: Archive }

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
  readonly desktop?: boolean
  readonly onPriority?: MissionCardProps['onPriority']
  readonly onArchive?: MissionCardProps['onArchive']
  readonly section: ColumnSection | BucketSection
  readonly draftList?: ReactNode
  readonly draftsReady?: boolean
  readonly archiveCollapsed?: boolean
  readonly toggleArchive?: () => void
  readonly single?: boolean
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly focused?: boolean
  readonly dragging?: boolean
  readonly dropTarget?: boolean
  readonly onHeadPointerDown?: (event: ReactPointerEvent<HTMLElement>) => void
  readonly onGripPointerDown?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripPointerMove?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripPointerUp?: (event: ReactPointerEvent<HTMLButtonElement>) => void
  readonly onGripKeyDown?: (event: ReactKeyboardEvent<HTMLButtonElement>) => void
  readonly onGripFocus?: () => void
  readonly onStartColumnDrag?: (id: MissionBoardColumnId, event: ReactPointerEvent<HTMLElement>) => void
  readonly onColumnKeyDown?: (id: MissionBoardColumnId, event: ReactKeyboardEvent<HTMLButtonElement>) => void
  readonly onColumnFocus?: (id: MissionBoardColumnId) => void
  /** Folded to the column head: the card list is not rendered. Only 已归档 uses it. */
  readonly collapsed?: boolean
  /** Given → the head toggles the fold on a click that was not a drag. */
  readonly onToggleCollapsed?: () => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly onOpenGate?: MissionCardProps['onOpenGate']
  readonly peekedId?: string | null
}

function CardStack({ desktop, items, gates, connected, onOpenDetail, onOpenGate, onPriority, onArchive, peekedId }: {
  readonly desktop?: boolean
  readonly onPriority?: MissionCardProps['onPriority']
  readonly onArchive?: MissionCardProps['onArchive']
  readonly items: readonly WorkItemDto[]
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly onOpenGate?: MissionCardProps['onOpenGate']
  readonly peekedId?: string | null
}) {
  return (
    <div className="col__list">
        {items.map((item) => (
          <MissionCard
            key={item.id}
            desktop={desktop}
            item={item}
            gates={gates}
            connected={connected}
            onOpenDetail={onOpenDetail}
            onOpenGate={onOpenGate}
            onPriority={onPriority}
            onArchive={onArchive}
            peeked={peekedId === item.id}
          />
        ))}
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

export const MissionBoardColumn = memo(function MissionBoardColumn({
  desktop, section: rawSection, gates, connected, draftList, draftsReady = true, archiveCollapsed, toggleArchive, single,
  focused = false, dragging = false, dropTarget = false,
  onHeadPointerDown, onGripPointerDown, onGripPointerMove, onGripPointerUp, onGripKeyDown, onGripFocus,
  onStartColumnDrag, onColumnKeyDown, onColumnFocus,
  collapsed = false, onToggleCollapsed,
  onOpenDetail, onOpenGate, onPriority, onArchive, peekedId = null,
}: MissionBoardColumnProps) {
  const section = asColumnSection(rawSection)
  const active = section.bucket === 'attention' || section.bucket === 'running'
  const ordered = useMemo(() => [...section.items].sort(active ? byActivePriority : byUpdatedDesc), [section.items, active])
  const other = useMemo(() => section.other && [...section.other].sort(byActivePriority), [section.other])
  const archived = useMemo(() => section.includeArchive ? [...section.archived.items].sort(byUpdatedDesc) : [], [section.includeArchive, section.archived.items])
  const failed = archived.filter(item => item.state === 'failed').length
  const known = section.id === 'todo' ? draftsReady : connected
  const empty = known && !section.count && !other?.length && !archived.length
  const stack = { desktop, gates, connected, onOpenDetail, onOpenGate, onPriority, onArchive, peekedId }
  const title = section.title
  const count = boardTrackCount(section)
  const Glyph = trackGlyph[section.id]
  const showArchive = section.includeArchive && archived.length > 0
  // Tap-vs-drag on the head (dot / title / count). The grip itself still owns the column
  // reorder drag; these handlers only watch the same pointer events to tell a click from
  // that drag. Refs, not state: a drag re-renders at pointermove rate.
  const gestureRef = useRef<HeadGesture | null>(null)
  const draggedRef = useRef(false)
  const archiveHead = useRef<HTMLButtonElement>(null)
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
      aria-label={section.id === 'todo' ? title : `${title} · ${count} 项任务`}
      data-mission-column={section.id}
      data-collapsed={collapsed ? 'true' : undefined}
    >
      {/* board-column.tsx: mb-2 flex items-center justify-between gap-2 px-1.5;
       * StatusHeading (donor StatusIcon + name) + muted count, then the trailing ... / + icon affordances. */}
      <header
        className={`col__head${!single ? ' is-draggable' : ''}`}
        title={single ? undefined : '拖动调整列顺序 · Alt+方向键换序'}
        onPointerDown={!single ? (onHeadPointerDown ?? (onStartColumnDrag ? (e) => onStartColumnDrag(section.id, e) : undefined)) : undefined}
      >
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
              disabled={single}
              aria-label={single ? title : `拖动调整列顺序：${title}`}
              title={single ? undefined : '拖动调整列顺序 · Alt+方向键换序 · Esc 取消'}
              data-focused={focused ? 'true' : undefined}
              aria-expanded={onToggleCollapsed ? !collapsed : undefined}
              onPointerDown={onGripPointerDown ?? (onStartColumnDrag ? (e) => onStartColumnDrag(section.id, e) : undefined)}
              onPointerMove={onGripPointerMove}
              onPointerUp={onGripPointerUp}
              onPointerCancel={onGripPointerUp}
              onKeyDown={onGripKeyDown ?? (onColumnKeyDown ? (e) => onColumnKeyDown(section.id, e) : undefined)}
              onFocus={onGripFocus ?? (onColumnFocus ? () => onColumnFocus(section.id) : undefined)}
            >
              <Glyph data-mc="status-icon" size={16} aria-hidden />
            </button>
            <span className="col__title">{title}</span>
          </span>
          {(section.id !== 'todo' || draftsReady) && <span className="col__count" data-mission-column-count={section.id}>{count}</span>}
          {!single && <GripVertical size={13} strokeWidth={1.8} className="col__drag-hint" aria-hidden="true" />}
        </div>
        <div className="col__affordances">
          {showArchive && <button type="button" className="board-link" data-archive-jump=""
            title="跳到已归档任务" aria-label={'跳到已归档任务' + (failed ? '，失败 ' + failed : '')}
            onClick={() => {
              if (archiveCollapsed) toggleArchive?.()
              archiveHead.current?.focus()
              archiveHead.current?.scrollIntoView({ block: 'start', inline: 'nearest' })
            }}>
            {failed ? <span className="board-danger">失败 {failed}</span> : <Archive size={16} aria-hidden />}
          </button>}
        </div>
      </header>
      {!collapsed && <div className="col__scroll">
        {draftList ?? (ordered.length ? <CardStack items={ordered} {...stack} /> : !empty ? null : <p className="col__hint" data-mission-empty-column={section.id}>
          <Inbox size={16} aria-hidden="true" />
          <span>{{ todo: '暂无待办', attention: '暂无待处理事项', running: '暂无进行中的任务', completed: '完成的任务将显示在这里', archived: '暂无归档' }[section.id]}</span>
        </p>)}
        {other && other.length > 0 && <section className="board-subgroup" data-board-group="other" aria-label="其他待处理">
          <CardStack items={other} {...stack} />
        </section>}
        {showArchive && <section className="board-subgroup" data-board-group="archived" data-mission-column="archived"
          data-mission-section="archived" aria-label="已归档">
          <button type="button" ref={archiveHead} className="board-archive-toggle" aria-expanded={!archiveCollapsed}
            onClick={toggleArchive}>
            <ChevronDown size={16} aria-hidden /><span className="col__title">已归档</span>
            <span className="board-archive-toggle__count" aria-hidden="true">{archived.length}</span>
            <span className="sr-only" data-mission-column-count="archived">{archived.length}</span>
          </button>
          {!archiveCollapsed && (archived.length
            ? <CardStack items={archived} {...stack} />
            : <p className="col__hint" data-mission-empty-column="archived">暂无归档</p>)}
        </section>}
      </div>}
    </section>
  )
})

function byUpdatedDesc(a: WorkItemDto, b: WorkItemDto): number {
  return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
}

/** Within each active lane only. Never mutate the shared snapshot / search results. */
export function byActivePriority(a: WorkItemDto, b: WorkItemDto): number {
  return a.priority - b.priority || byUpdatedDesc(a, b) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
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
