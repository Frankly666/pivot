/* SA-41 · Multica shell 1:1 re-copy on top of the Pivot kernel.
 * Sources: /workspace/multica packages/views/layout/{dashboard-layout,app-rail,space-panel,
 *   panels/work-panel,panels/views-section,panels/work-tree,page-header}.tsx,
 *   packages/views/issues/components/{board-view,board-column,board-card,issue-peek}.tsx,
 *   packages/ui/styles/{tokens,theme-variables}.css; live shots in multica-shell-1to1/live-multica.
 * Board is now a fluid flex strip between the Work panel and the right peek — the centered
 * 664 wall and the dispatch-only left shell are abolished. Pivot kernel hooks are preserved:
 * MissionComposer global dispatch, enterWalker, continueTask, timeline, SA-38 no card actions.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type FocusEvent, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { LayoutGroup } from 'motion/react'
import type { CardAction, CardActionRequest, MessageSubmissionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'
import { openGateFor } from './cardActions'
import { MissionBoardColumn } from './MissionBoardColumn'
import { SearchCommand } from '../search/SearchCommand'
import { MissionTaskModal } from './MissionTaskModal'
import { SessionGatePeek } from './SessionGatePeek'
import { TakeoverPanel } from './TakeoverPanel'
import {
  gateForSessionCard, isSessionGateCard, sessionActionContext, withSessionGate,
} from './sessionGates'
import { buildMissionProjection, type ColumnSection, type MissionBoardColumnId } from './missionProjection'
import { AnimatePresence, columnLayoutTransition, motion, useReduceMotion } from './boardMotion'
import { loadColumnOrder, moveColumn, persistColumnOrder } from './columnOrder'
import { countMissionBuckets, classifyBucket } from '../../lib/missionCounts'
import { PageHeader, WorkPanel, WORK_VIEW_META, type WorkViewKey } from '../shell/MulticaChrome'
import { GlobalSuperAgentDrawer } from './GlobalSuperAgentDrawer'
import { subscribeGlobalDispatch } from './globalDispatch'

type DragState = {
  readonly id: MissionBoardColumnId
  readonly startX: number
  readonly offset: number
  readonly targetIndex: number
}

/** Pointer x → insertion index using the column midlines (MOTION.md). */
export function dropIndexAt(centers: readonly number[], pointerX: number, sourceIndex: number): number {
  let index = 0
  for (const center of centers) if (pointerX >= center) index += 1
  const insertion = Math.max(0, Math.min(centers.length, index))
  return Math.max(0, Math.min(centers.length - 1, insertion > sourceIndex ? insertion - 1 : insertion))
}

/** Column reorder is display-only: the exact same task-state sections are returned in a new order. */
export function orderColumns(sections: readonly ColumnSection[], order: readonly MissionBoardColumnId[]): readonly ColumnSection[] {
  return order.map((id) => sections.find((section) => section.id === id)).filter((section): section is ColumnSection => !!section)
}

export default function MissionControlStage({ view, dispatch, openWorkbench, runCardAction, mission, shellChrome }: ScreenProps) {
  const transport = useMemo(() => new KernelTransport(), [])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  // SA-44: no selection → the global Super Agent conversation lives in the RIGHT drawer.
  const [globalDrawerOpen, setGlobalDrawerOpen] = useState(true)
  // 已归档 folds to its column head by default; a click on that head toggles it. Display-only, not persisted.
  const [archivedCollapsed, setArchivedCollapsed] = useState(true)
  const [columnOrder, setColumnOrder] = useState<readonly MissionBoardColumnId[]>(loadColumnOrder)
  const [drag, setDrag] = useState<DragState | null>(null)
  const [keyboardColumn, setKeyboardColumn] = useState<MissionBoardColumnId | null>(null)
  // SA-41 kernel mapping: Multica view rows → Pivot filters / missionCounts / board projection.
  const [activeView, setActiveView] = useState<WorkViewKey>('all_issues')
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null)
  // idle | chooser | panel: the takeover panel lives in the main area, never in the 320×240 card host.
  const [takeover, setTakeover] = useState<{ item: WorkItemDto; walkers: readonly WalkerDto[] } | null>(null)
  const taskTriggerRef = useRef<HTMLElement | null>(null)
  const wallRef = useRef<HTMLDivElement>(null)
  const dockRef = useRef<HTMLDivElement>(null)
  const boardRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<DragState | null>(null)
  const reduce = useReduceMotion()
  const searchQuery = mission?.searchQuery ?? ''
  const onSearchChange = mission?.onSearchChange ?? (() => undefined)
  const boardCounts = useMemo(() => countMissionBuckets(view.items), [view.items])

  const openTask = useCallback((item: WorkItemDto) => {
    taskTriggerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setGlobalDrawerOpen(false)
    setSelectedId((current) => (current === item.id ? null : item.id))
  }, [])
  // SA-44 focus path: New / rail compose / column + / AppShell.focusDispatch all
  // open the global right drawer; the ONE Multica CommentInput owns the focus
  // fn (composer-focus.ts registry, queued until mount).
  // rightDrawer: global SA composer lives on the right, never in the left tree.
  const openGlobalDrawer = useCallback(() => { setSelectedId(null); setGlobalDrawerOpen(true) }, [])
  const closeGlobalDrawer = useCallback(() => setGlobalDrawerOpen(false), [])
  useEffect(() => subscribeGlobalDispatch(openGlobalDrawer), [openGlobalDrawer])
  // chat-page.tsx: `layout={isCompact ? "float" : "dock"}` — useIsCompact's
  // COMPACT_BREAKPOINT = 768 (`max-width: 767px`); too-narrow docked hosts fall
  // back inside IssuePeekHost.
  const [isCompact, setIsCompact] = useState<boolean | undefined>(undefined)
  useEffect(() => {
    const query = window.matchMedia('(max-width: 767px)')
    const sync = () => setIsCompact(window.innerWidth < 768)
    query.addEventListener('change', sync)
    sync()
    return () => query.removeEventListener('change', sync)
  }, [])
  const enterWalker = useCallback((item: WorkItemDto) => {
    void transport.fetchWalkers(item.id).then((walkers) => {
      setTakeover({ item, walkers })
    }).catch(() => setTakeover({ item, walkers: [] }))
  }, [transport])
  const closeTakeover = useCallback(() => setTakeover(null), [])
  const closeTask = useCallback(() => {
    setSelectedId(null)
    taskTriggerRef.current?.focus()
  }, [])
  const handleTaskFocus = useCallback((event: FocusEvent<HTMLDivElement>) => {
    if (event.target.closest('[data-mission-card-id]') || event.target === event.currentTarget) {
      taskTriggerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    }
  }, [])
  // W-A03/W-B03 second rework: 待你处理 receives EVERY session-level
  // (`task_id:null`) open clarify gate from the snapshot — one pseudo card per
  // gate, each id bound to its own gate id. No new column / style, and no
  // `/user/tasks/*` traffic for them.
  const boardItems = useMemo(() => withSessionGate(view.items, view.gates), [view.items, view.gates])
  // The detail follows the live projection: the open task is always the current row, never a stale copy.
  const selectedItem = useMemo(() => (selectedId
    ? boardItems.find((item) => item.id === selectedId) ?? null
    : null), [boardItems, selectedId])
  const isSessionPeek = !!selectedItem && isSessionGateCard(selectedItem.id)
  // The open peek follows the selected card's own gate (never the first one).
  const sessionGate = useMemo(() => (selectedItem ? gateForSessionCard(selectedItem, view.gates) : undefined), [selectedItem, view.gates])
  // Every accepted worker event rewrites the task row (`updated_at`), so a changed stamp means an SSE
  // task push for this task arrived and the open detail re-reads its timeline.
  const selectedStamp = selectedItem ? `${selectedItem.id}|${selectedItem.updated_at}|${selectedItem.state}|${selectedItem.iteration}|${selectedItem.artifacts.length}` : ''
  const continueTask = useCallback(async (submission: MessageSubmissionDto) => {
    if (!selectedId || isSessionPeek) throw new Error('任务详情已关闭')
    return await dispatch.sendMessage(submission)
  }, [dispatch, selectedId, isSessionPeek])
  const send = useCallback(async (submission: MessageSubmissionDto) => {
    try { return await dispatch.sendMessage(submission) }
    catch (cause) {
      throw cause
    }
  }, [dispatch])
  const execute = useCallback(async (request: CardActionRequest) => {
    if (!runCardAction) throw new Error('当前界面不支持卡片动作')
    await runCardAction(request)
  }, [runCardAction])

  const runAction = useCallback((item: WorkItemDto, action: CardAction, text?: string) => {
    // SA-62 W0 rework: the session clarify card carries no kernel task id; its
    // context binds the real gate id so resolveGate is the only outbound path.
    const context = sessionActionContext(item, view.gates, action)
    // SA-38 rework: the peek 「补充说明…」 sheet converts sheet → followup with typed text.
    void execute({ action, context, commandId: '', text }).catch(() => undefined)
  }, [view.gates, execute])

  useEffect(() => {
    const wall = wallRef.current
    const dock = dockRef.current
    if (!wall || !dock || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => { wall.style.setProperty('--dock-h', `${dock.offsetHeight}px`) })
    observer.observe(dock)
    return () => observer.disconnect()
  }, [])

  const proj = useMemo(() => buildMissionProjection(view.items, searchQuery), [view.items, searchQuery])
  // Kernel hook: view row filter + project grouping narrow the card rows; column semantics stay Pivot.
  const viewItems = useMemo(() => {
    const filter = WORK_VIEW_META[activeView].filter
    let items = boardItems
    if (filter && filter !== 'all') items = items.filter((item) => classifyBucket(item) === filter)
    if (activeProjectId) {
      const project = activeProjectId.replace(/^project:/, '')
      items = items.filter((item) => (item.repo?.trim() || item.plugin?.trim() || '无项目') === project)
    }
    return items
  }, [boardItems, activeView, activeProjectId])
  const viewProj = useMemo(() => buildMissionProjection(viewItems, searchQuery), [viewItems, searchQuery])
  const sections = useMemo(() => orderColumns(viewProj.sections, columnOrder), [viewProj.sections, columnOrder])

  /** Geometry is read from the layout slots (offsetLeft/offsetWidth are transform-free). */
  const columnCenters = useCallback((): readonly number[] => {
    const board = boardRef.current
    if (!board) return []
    const origin = board.getBoundingClientRect().left
    return columnOrder.map((id) => {
      const node = board.querySelector<HTMLElement>(`[data-mission-column-id="${id}"]`)
      return node ? origin + node.offsetLeft + node.offsetWidth / 2 : 0
    })
  }, [columnOrder])

  const commitDrag = useCallback((state: DragState) => {
    const next = moveColumn(columnOrder, state.id, state.targetIndex)
    if (next.some((id, index) => id !== columnOrder[index])) {
      setColumnOrder(next)
      persistColumnOrder(next)
    }
  }, [columnOrder])

  const setDragging = (state: DragState | null) => { dragRef.current = state; setDrag(state) }

  const startColumnDrag = (id: MissionBoardColumnId, event: ReactPointerEvent<HTMLButtonElement>) => {
    const sourceIndex = columnOrder.indexOf(id)
    if (sourceIndex < 0 || event.button !== 0) return
    event.preventDefault()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    setDragging({ id, startX: event.clientX, offset: 0, targetIndex: sourceIndex })
  }
  const moveColumnDrag = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const state = dragRef.current
    if (!state) return
    const offset = event.clientX - state.startX
    const targetIndex = dropIndexAt(columnCenters(), event.clientX, columnOrder.indexOf(state.id))
    setDragging({ ...state, offset, targetIndex })
  }
  const endColumnDrag = (cancel = false) => {
    const state = dragRef.current
    setDragging(null)
    if (state && !cancel) commitDrag(state)
  }

  useEffect(() => {
    if (!drag) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); endColumnDrag(true) } }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  const shiftColumn = (id: MissionBoardColumnId, delta: number) => {
    const from = columnOrder.indexOf(id)
    const to = Math.max(0, Math.min(columnOrder.length - 1, from + delta))
    if (from < 0 || to === from) return
    const next = moveColumn(columnOrder, id, to)
    setColumnOrder(next)
    persistColumnOrder(next)
  }
  const onColumnKeyDown = (id: MissionBoardColumnId, event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (!event.altKey || (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight')) return
    event.preventDefault()
    shiftColumn(id, event.key === 'ArrowLeft' ? -1 : 1)
  }

  /* SA-44 · Global Super Agent conversation / dispatch: Multica's docked side peek
      (chat-page.tsx `layout={isCompact ? "float" : "dock"}`). The host wraps the
      whole stage (`page={stage}`): its content gives up the panel width with
      marginRight, so Todo / 进行中 / 待你处理 stay whole and the board keeps its
      own peek-width trailing spacer. `data-right-drawer="global"` stays on the
      drawer panel, whose sticky comment-composer is keyed off that attribute. */
  const stage = (
    <div className="mission-stage" data-mission-control-stage data-right-drawer={globalDrawerOpen && !selectedItem ? 'global' : undefined} onFocusCapture={handleTaskFocus}>
      {/* space-panel.tsx / work-panel.tsx: real 视图 + 项目 tree, dispatch at the bottom. */}
      <WorkPanel
        items={view.items}
        counts={boardCounts}
        projection={proj}
        activeView={activeView}
        onSelectView={setActiveView}
        activeProjectId={activeProjectId}
        onSelectProject={setActiveProjectId}
        onOpenDetail={openTask}
        peekedId={selectedId}
        mission={mission}
        onSendMessage={send}
      />
      {/* User 20:19: the Work panel footer owns the shared MulticaCommentComposer. */}

      <div className="mission-page">
        {/* page-header.tsx: single 48px Multica row (title + filter | display + new). */}
        <PageHeader
          title={activeView === 'all_issues' ? '全部任务' : WORK_VIEW_META[activeView].label}
          counts={boardCounts}
          connected={view.connected}
          paused={shellChrome?.paused ?? false}
          onlineWorkers={shellChrome?.onlineWorkers ?? 0}
          workerTotal={shellChrome?.workerTotal ?? 0}
          notesOpen={mission?.notesOpen}
          notesText={mission?.notesText}
          onToggleNotes={mission?.onToggleNotes}
          onNotesTextChange={mission?.onNotesTextChange}
          onSendNotesToComposer={mission?.onSendNotesToComposer}
          onOpenSettings={shellChrome?.onOpenSettings}
          onOpenAppearance={shellChrome?.onOpenAppearance}
          onTogglePause={shellChrome?.onTogglePause}
        />
        <div className="scroll" ref={wallRef}>
          <div className={`wall ${view.connected ? '' : 'is-stale'}`}>
            {!view.connected ? (
              <div className="offline-bar" role="status" data-mission-offline>
                <span className="dot" data-state="archived" aria-hidden="true" />
                <span><strong>控制面未连接</strong> — 暂不可发送或派发任务</span>
                <Button onClick={dispatch.retryConnect}>重新连接</Button>
              </div>
            ) : null}

            {/* board-view.tsx: flex flex-1 min-h-0 gap-4 overflow-x-auto p-2 + trailing peek spacer. */}
            <LayoutGroup id="mission-board">
              <div className="board" ref={boardRef} data-mission-board data-mission-filter="all" data-mission-column-order={columnOrder.join(',')}>
                {sections.map((section, index) => {
                  const dragging = drag?.id === section.id
                  const sourceIndex = drag ? columnOrder.indexOf(drag.id) : -1
                  const dropLine = !!drag && drag.targetIndex === index && index !== sourceIndex
                  const dropSlot = !!drag && drag.targetIndex === index
                  const collapsed = section.id === 'archived' && archivedCollapsed
                  return (
                    <motion.div
                      key={section.id}
                      className={`col-wrap${dragging ? ' is-dragging' : ''}${dropSlot ? ' is-drop-slot' : ''}`}
                      data-mission-column-id={section.id}
                      data-collapsed={collapsed ? 'true' : undefined}
                      layout={reduce ? false : 'position'}
                      animate={reduce || !dragging ? { x: 0 } : { x: drag.offset }}
                      transition={reduce ? { duration: 0 } : columnLayoutTransition}
                      style={{ ...(dragging ? { zIndex: 12 } : {}) }}
                    >
                      {dropLine ? <div className="board__drop-line" aria-hidden="true" data-mission-drop-line={index} /> : null}
                      <MissionBoardColumn
                        section={section}
                        gates={view.gates}
                        connected={view.connected}
                        focused={keyboardColumn === section.id}
                        dragging={dragging}
                        dropTarget={dropSlot && !dragging}
                        onGripPointerDown={(event) => startColumnDrag(section.id, event)}
                        onGripPointerMove={moveColumnDrag}
                        onGripPointerUp={() => endColumnDrag(false)}
                        onGripKeyDown={(event) => onColumnKeyDown(section.id, event)}
                        onGripFocus={() => setKeyboardColumn(section.id)}
                        collapsed={collapsed}
                        onToggleCollapsed={section.id === 'archived' ? () => setArchivedCollapsed((value) => !value) : undefined}
                        onOpenDetail={openTask}
                        peekedId={selectedId}
                      />
                    </motion.div>
                  )
                })}
                {sections.every((section) => section.count === 0) ? <div className="board__no-issues" data-board-empty>No issues</div> : null}
              </div>
            </LayoutGroup>
            {/* SA-84 #3: 已完成 is the last column INSIDE the horizontal scroller; the bottom
             * 已完成 fold is gone. 已归档 / 已完成 are only reachable by scrolling right. */}
          </div>
        </div>
      </div>

      {takeover ? (
        <TakeoverPanel item={takeover.item} walkers={takeover.walkers} transport={transport} onClose={closeTakeover} />
      ) : null}

      {/* SA-42 D: Multica SearchCommand palette, opened by rail SearchButton / ⌘K. */}
      <SearchCommand
        open={mission?.searchOpen ?? false}
        query={searchQuery}
        onQueryChange={onSearchChange}
        onClose={mission?.onCloseSearch ?? (() => undefined)}
        items={view.items}
        onOpenDetail={openTask}
      />

      <AnimatePresence initial={false}>
      {selectedItem && isSessionPeek && sessionGate ? (
        <SessionGatePeek
          key={`session-gate-peek:${sessionGate.id}`}
          item={selectedItem}
          gate={sessionGate}
          connected={view.connected}
          onClose={closeTask}
          onRunAction={(action, text) => runAction(selectedItem, action, text)}
        />
      ) : null}
      {selectedItem && !isSessionPeek ? (
        <MissionTaskModal
          key="mission-peek"
          variant="peek"
          item={selectedItem}
          gate={openGateFor(selectedItem, view.gates)}
          connected={view.connected}
          onClose={closeTask}
          onContinue={continueTask}
          transport={transport}
          tasks={view.items}
          activeTurnId={view.activeTurnId}
          activeTurnStatus={view.activeTurnStatus}
          dispatchedTurnId={view.dispatchedTurnId}
          lastTurnStatus={view.lastTurnStatus}
          preferences={view.preferences}
          settings={view.settings}
          dispatch={dispatch}
          onConfigureModel={openWorkbench ?? (() => undefined)}
          onEnterWalker={enterWalker}
          onSelectTask={(child) => setSelectedId(child.id)}
          onRunAction={(action, text) => runAction(selectedItem, action, text)}
          gates={view.gates}
          revision={selectedStamp}
          messages={view.messages}
          consoleState={view}
        />
      ) : null}
      </AnimatePresence>
    </div>
  )
  /* chat-page.tsx `layout={isCompact ? "float" : "dock"}`: the host wraps the
   * whole stage, so the board yields the docked panel's width with marginRight
   * and Todo / 进行中 / 待你处理 stay whole. No separate width scheme. */
  return (
    <GlobalSuperAgentDrawer
      state={view}
      onSend={send}
      onClose={closeGlobalDrawer}
      layout={isCompact ? 'float' : 'dock'}
      open={globalDrawerOpen && !selectedItem}
      page={stage}
    />
  )
}
