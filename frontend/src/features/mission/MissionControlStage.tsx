/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionControlStage.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:898 (data-act="cancel")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type FocusEvent, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { LayoutGroup } from 'motion/react'
import type { CardAction, CardActionRequest, MessageSubmissionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'
import { actionContext, openGateFor } from './cardActions'
import { BoardArchiveFold, MissionBoardColumn } from './MissionBoardColumn'
import { BoardSubbar } from './BoardSubbar'
import { MissionComposer } from './MissionComposer'
import { MissionTaskModal } from './MissionTaskModal'
import { TakeoverPanel } from './TakeoverPanel'
import { buildMissionProjection, type ColumnSection, type MissionBoardColumnId } from './missionProjection'
import { AnimatePresence, columnLayoutTransition, motion, useReduceMotion } from './boardMotion'
import { loadColumnOrder, moveColumn, persistColumnOrder } from './columnOrder'
import { countMissionBuckets } from '../../lib/missionCounts'

type DragState = {
  readonly id: MissionBoardColumnId
  readonly startX: number
  readonly offset: number
  readonly targetIndex: number
}

/** Pointer x → insertion index using the three column midlines (MOTION.md). */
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

export default function MissionControlStage({ view, dispatch, openWorkbench, runCardAction, mission }: ScreenProps) {
  const transport = useMemo(() => new KernelTransport(), [])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [archiveOpen, setArchiveOpen] = useState(false)
  const [columnOrder, setColumnOrder] = useState<readonly MissionBoardColumnId[]>(loadColumnOrder)
  const [drag, setDrag] = useState<DragState | null>(null)
  const [keyboardColumn, setKeyboardColumn] = useState<MissionBoardColumnId | null>(null)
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
    setSelectedId((current) => (current === item.id ? null : item.id))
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
  // The detail follows the live projection: the open task is always the current row, never a stale copy.
  const selectedItem = useMemo(() => (selectedId ? view.items.find((item) => item.id === selectedId) ?? null : null), [view.items, selectedId])
  // Every accepted worker event rewrites the task row (`updated_at`), so a changed stamp means an SSE
  // task push for this task arrived and the open detail re-reads its timeline.
  const selectedStamp = selectedItem ? `${selectedItem.id}|${selectedItem.updated_at}|${selectedItem.state}|${selectedItem.iteration}|${selectedItem.artifacts.length}` : ''
  const continueTask = useCallback(async (submission: MessageSubmissionDto) => {
    if (!selectedId) throw new Error('任务详情已关闭')
    return await dispatch.sendMessage(submission)
  }, [dispatch, selectedId])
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
    const context = actionContext(item, view.gates, action)
    if (action.kind !== 'followup') {
      void execute({ action, context, commandId: '', text }).catch(() => undefined)
      return
    }
    // SA-38 rework: the peek 「补充说明…」 sheet converts sheet → followup with typed text;
    // forward it so the message is not sent empty (cardActionRunner uses `text ?? ''`).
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
  const sections = useMemo(() => orderColumns(proj.sections, columnOrder), [proj.sections, columnOrder])
  const historySurfacedBySearch = searchQuery.trim().length > 0 && proj.history.count > 0

  /** Geometry is read from the three layout slots (offsetLeft/offsetWidth are transform-free):
   * the lifted ghost's translateX must never move the midlines used for the drop hit test. */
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

  return (
    <div className="mission-stage" data-mission-control-stage data-peek-open={selectedItem ? 'true' : undefined} onFocusCapture={handleTaskFocus}>
      {/* SA-33 architecture: left 「工作」rail = Super Agent global dispatch (moved out of the bottom-centre dock). */}
      <aside className="work-rail" data-work-rail aria-label="工作">
        <header className="work-rail__head"><span className="work-rail__title">工作</span></header>
      <div className="dock-wrap work-rail__dock" ref={dockRef}>
        <div className="dock work-rail__dispatch" data-left-dispatch>
          <MissionComposer
            connected={view.connected}
            activeTurnId={view.activeTurnId}
            activeTurnStatus={view.activeTurnStatus}
            dispatchedTurnId={view.dispatchedTurnId}
            lastTurnStatus={view.lastTurnStatus}
            seedText={mission?.seedText ?? ''}
            seedRevision={mission?.seedRevision ?? 0}
            tasks={view.items}
            preferences={view.preferences}
            settings={view.settings}
            dispatch={dispatch}
            transport={transport}
            onUpload={(file, name, signal) => transport.uploadAttachment(file, name, signal)}
            onSend={send}
            onConfigureModel={openWorkbench ?? (() => undefined)}
            dispatchRail
          />
        </div>
      </div>
      </aside>
      <div className="scroll" ref={wallRef}>
        <div className={`wall ${view.connected ? '' : 'is-stale'}`}>
          {!view.connected ? (
            <div className="offline-bar" role="status" data-mission-offline>
              <span className="dot" data-state="archived" aria-hidden="true" />
              <span><strong>控制面未连接</strong> — 暂不可发送或派发任务</span>
              <Button onClick={dispatch.retryConnect}>重新连接</Button>
            </div>
          ) : null}

          <BoardSubbar counts={boardCounts} searchQuery={searchQuery} onSearchChange={onSearchChange} />

          <LayoutGroup id="mission-board">
            <div className="board" ref={boardRef} data-mission-board data-mission-filter="all" data-mission-column-order={columnOrder.join(',')}>
              {sections.map((section, index) => {
                const dragging = drag?.id === section.id
                const sourceIndex = drag ? columnOrder.indexOf(drag.id) : -1
                const dropLine = !!drag && drag.targetIndex === index && index !== sourceIndex
                const dropSlot = !!drag && drag.targetIndex === index
                return (
                  <motion.div
                    key={section.id}
                    className={`col-wrap${dragging ? ' is-dragging' : ''}${dropSlot ? ' is-drop-slot' : ''}`}
                    data-mission-column-id={section.id}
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
                      onOpenDetail={openTask}
                      peekedId={selectedId}
                    />
                  </motion.div>
                )
              })}
            </div>
          </LayoutGroup>
          {/* SA-33: history (已完成 + 已归档) lives in the board-level archive fold, collapsed by default. */}
          <BoardArchiveFold
            history={proj.history}
            open={archiveOpen || historySurfacedBySearch}
            onToggle={() => setArchiveOpen((value) => !value)}
            gates={view.gates}
            connected={view.connected}
            onOpenDetail={openTask}
            peekedId={selectedId}
          />
        </div>
      </div>

      {takeover ? (
        <TakeoverPanel item={takeover.item} walkers={takeover.walkers} transport={transport} onClose={closeTakeover} />
      ) : null}


      <AnimatePresence initial={false}>
      {selectedItem ? (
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
          onRunAction={(action, text) => runAction(selectedItem, action, text)}
          gates={view.gates}
          revision={selectedStamp}
        />
      ) : null}
      </AnimatePresence>
    </div>
  )
}

