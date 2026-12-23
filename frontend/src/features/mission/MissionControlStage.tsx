import { exposeFocusedColumn, followColumn, revealColumn } from './columnScrollTarget'
import { Button } from '../../ui/primitives'
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { Inbox, LoaderCircle, Plus, RefreshCw, WifiOff, X } from 'lucide-react'
import { LayoutGroup } from 'motion/react'
import type { CardAction, CardActionRequest, MessageSubmissionDto, WorkItemDto } from '../../contracts/api'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { MissionBoardColumn } from './MissionBoardColumn'
import { SearchCommand } from '../search/SearchCommand'
import { findGateModel, GateDecisionDialog } from './GateDecision'
import { SessionGatePeek } from './SessionGatePeek'
import {
  gateForSessionCard, isSessionGateCard, sessionActionContext, withSessionGate,
} from './sessionGates'
import { buildMissionProjection, type MissionBoardColumnId } from './missionProjection'
import { AnimatePresence, BoardColumnMotion, useReduceMotion } from './boardMotion'
import { useBoardColumns } from './useBoardColumns'
import { countMissionBuckets, classifyBucket } from '../../lib/missionCounts'
import { PageHeader, WorkPanel, WORK_VIEW_META, type WorkViewKey } from '../shell/MulticaChrome'
import { OrcaChatHost } from './OrcaChatHost'
import { requestGlobalDispatch, subscribeGlobalDispatch } from './globalDispatch'
import { BoardTransitions, boardCard } from './BoardTransitions'
import { boardTrackCount, boardTracks, laneMap } from './boardTracks'
import { TodoColumnBody } from './TodoColumnBody'
import { useBoardTodos } from './useBoardTodos'

import { useMobilePanel } from './useMobilePanel'
import '../../styles/mobile-board.css'
import './boardWorkflow.css'
import './desktopBoard.css'
import './boardSurface.css'

const desktopBoard = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
  ? window.matchMedia('(min-width: 1024px) and (pointer: fine)') : null
const compactWorkPanel = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
  ? window.matchMedia('(max-width: 900px)') : null
function subscribeWorkPanel(refresh: () => void) {
  compactWorkPanel?.addEventListener('change', refresh)
  return () => compactWorkPanel?.removeEventListener('change', refresh)
}
function subscribeDesktop(refresh: () => void) {
  desktopBoard?.addEventListener('change', refresh)
  return () => desktopBoard?.removeEventListener('change', refresh)
}

const ignoreSearch = () => undefined
const NON_BLANK_BOARD_TARGET = [
  'button', 'a', 'input', 'textarea', 'select', 'summary', 'label',
  '[role="button"]', '[role="option"]', '[role="menuitem"]', '[role="dialog"]', '[role="listbox"]',
  '[data-mission-card-id]', '[data-todo-id]', '[data-todo-editor]', 'details.draft-actions', '[data-todo-linked]',
  '.mc-display', '.pop', '.board-shortcuts', '.offline-bar', '.board-notice', '.mobile-board-query',
  '.col__grip', '.board-link',
].join(', ')

function isBlankBoardClick(target: HTMLElement, container: HTMLElement): boolean {
  if (!container.contains(target)) return false
  if (target.closest(NON_BLANK_BOARD_TARGET)) return false
  const selection = typeof window !== 'undefined' ? window.getSelection?.()?.toString() : ''
  return !selection?.trim()
}

export { dropIndexAt, orderColumns } from './useBoardColumns'

export default function MissionControlStage({ view, dispatch, runCardAction, mission, shellChrome }: ScreenProps) {
  const desktop = useSyncExternalStore(subscribeDesktop, () => !!desktopBoard?.matches, () => false)
  const sidebarVisible = useSyncExternalStore(subscribeWorkPanel, () => compactWorkPanel?.matches === false, () => false)
  const transport = useMemo(() => new KernelTransport(), [])
  const panel = useMobilePanel()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [gateTarget, setGateTarget] = useState<{ itemId: string; gateId: string; opener: HTMLElement | null } | null>(null)
  const [localOpen, setLocalOpen] = useState(false)
  const globalDrawerOpen = mission?.chatOpen ?? localOpen
  const setGlobalDrawerOpen = mission?.setChatOpen ?? setLocalOpen
  // Revealing an Activity re-runs effects. Only an explicit Work click resets selection.
  const boardRequest = useRef(mission?.boardRequest)
  useEffect(() => {
    if (boardRequest.current === mission?.boardRequest) return
    boardRequest.current = mission?.boardRequest
    setSelectedId(null)
  }, [mission?.boardRequest])
  // Keep archived tasks accessible until the user folds the column.
  const [archivedCollapsed, setArchivedCollapsed] = useState(false)
  const [keyboardColumn, setKeyboardColumn] = useState<MissionBoardColumnId | null>(null)
  // SA-41 kernel mapping: Multica view rows → Pivot filters / missionCounts / board projection.
  const [viewsOpen, setViewsOpen] = useState(true)
  const [activeView, setActiveView] = useState<WorkViewKey>('all_issues')
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null)
  const taskTriggerRef = useRef<HTMLElement | null>(null)
  const searchOpener = useRef<HTMLElement | null>(null)
  const dispatchOpener = useRef<HTMLElement | null>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const searchReturnFocus = useCallback(() => {
    const opener = searchOpener.current
    if (opener?.getClientRects().length && !opener.closest('[inert]')) return opener
    return stageRef.current?.querySelector<HTMLElement>('[data-work-search]') ?? null
  }, [])
  const openSearch = mission?.onOpenSearch
  const launchSearch = openSearch ? (trigger: HTMLButtonElement) => {
    searchOpener.current = trigger
    openSearch()
  } : undefined
  const closeSearch = mission?.onCloseSearch
  const forgetSearchOpener = useCallback(() => { searchOpener.current = null }, [])
  const boardRef = useRef<HTMLDivElement>(null)
  const boardCurrent = view.connected && !view.activityResyncing
  const reduce = useReduceMotion() || !boardCurrent
  const searchQuery = mission?.searchQuery ?? ''
  const onSearchChange = mission?.onSearchChange ?? (() => undefined)

  const openTask = useCallback((item: WorkItemDto, origin?: HTMLElement | null) => {
    const active = document.activeElement
    const card = active?.closest<HTMLElement>('[data-mission-card-id]')
    const title = card?.dataset.missionCardId === item.id ? card.querySelector<HTMLElement>('.card__goal') : null
    taskTriggerRef.current = origin ?? title ?? (active?.closest('.mc-panel') && !sidebarVisible
      ? stageRef.current?.querySelector<HTMLElement>('button[aria-controls="work-panel"]') ?? null
      : active instanceof HTMLElement && active !== document.body ? active : null)
    dispatchOpener.current = null
    setGlobalDrawerOpen(false)
    setSelectedId((current) => (current === item.id ? null : item.id))
  }, [setGlobalDrawerOpen, sidebarVisible])
  const showTask = useCallback((item: WorkItemDto, origin?: HTMLElement | null) => {
    if (selectedId !== item.id && origin?.isConnected) taskTriggerRef.current = origin
    dispatchOpener.current = null
    setGlobalDrawerOpen(false)
    setSelectedId(item.id)
  }, [selectedId, setGlobalDrawerOpen])
  const openGlobalDrawer = useCallback(() => {
    dispatchOpener.current = null
    setSelectedId(null)
    setGlobalDrawerOpen(true)
  }, [setGlobalDrawerOpen])
  const openFullDispatch = (trigger: HTMLButtonElement) => {
    if (panel.open) panel.handOff()
    requestGlobalDispatch()
    dispatchOpener.current = trigger
  }
  const closeGlobalDrawer = useCallback(() => {
    const opener = dispatchOpener.current
    dispatchOpener.current = null
    setGlobalDrawerOpen(false)
    if (!opener) return
    requestAnimationFrame(() => {
      const active = document.activeElement
      if (dispatchOpener.current || (active !== document.body
        && !active?.closest('[data-orca-chat-panel][data-right-drawer="global"]'))) return
      const visible = (el?: HTMLElement | null) => !!el?.getClientRects().length && !el.closest('[inert]')
      const fallback = stageRef.current?.querySelector<HTMLElement>('button[aria-controls="work-panel"]')
      const target = visible(opener) ? opener : visible(fallback) ? fallback : null
      target?.focus({ preventScroll: true })
    })
  }, [setGlobalDrawerOpen])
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
  const lastRevealed = useRef<string | null>(null)
  // Only a selection moves the board. SSE updates and later manual scrolling
  // must not recenter it or touch any column's vertical scroll position.
  useEffect(() => {
    const board = boardRef.current
    if (!selectedId) { lastRevealed.current = null; return }
    if (!board || isCompact) return
    const column = board.querySelector('[data-mission-card-id][data-peeked="true"]')
      ?.closest<HTMLElement>('[data-mission-column-id]')
    if (!column) return
    if (selectedId !== lastRevealed.current && revealColumn(board, column, !!reduce)) lastRevealed.current = selectedId
    return followColumn(board, column)
  }, [selectedId, isCompact, reduce])
  const closeTask = useCallback(() => {
    const trigger = taskTriggerRef.current
    taskTriggerRef.current = null
    setSelectedId(null)
    requestAnimationFrame(() => {
      if (taskTriggerRef.current) return
      const fallback = trigger?.hasAttribute('data-work-search') ? searchReturnFocus() : null
      const target = trigger?.isConnected && trigger.getClientRects().length && !trigger.closest('[inert]')
        ? trigger : fallback ?? (selectedId && boardCard(boardRef.current, selectedId)?.querySelector<HTMLElement>('.card__goal'))
      if (target) target.focus({ preventScroll: true })
    })
  }, [selectedId, searchReturnFocus])
  // W-A03/W-B03 second rework: 待你处理 receives EVERY session-level
  // (`task_id:null`) open clarify gate from the snapshot — one pseudo card per
  // gate, each id bound to its own gate id. No new column / style, and no
  // `/user/tasks/*` traffic for them.
  const boardItems = useMemo(() => withSessionGate(view.items, view.gates), [view.items, view.gates])
  const boardCounts = useMemo(() => countMissionBuckets(boardItems, view.gates), [boardItems, view.gates])
  // The detail follows the live projection: the open task is always the current row, never a stale copy.
  const selectedItem = useMemo(() => (selectedId
    ? boardItems.find((item) => item.id === selectedId) ?? null
    : null), [boardItems, selectedId])
  const isSessionPeek = !!selectedItem && isSessionGateCard(selectedItem.id)
  // The open peek follows the selected card's own gate (never the first one).
  const sessionGate = useMemo(() => (selectedItem ? gateForSessionCard(selectedItem, view.gates) : undefined), [selectedItem, view.gates])
  // Every accepted worker event rewrites the task row (`updated_at`), so a changed stamp means an SSE
  // task push for this task arrived and the open detail re-reads its timeline.
  const send = useCallback(async (submission: MessageSubmissionDto) => {
    return dispatch.sendMessage(submission)
  }, [dispatch])
  const execute = useCallback(async (request: CardActionRequest) => {
    if (!runCardAction) throw new Error('当前界面不支持卡片动作')
    await runCardAction(request)
  }, [runCardAction])

  const openGate = useCallback((item: WorkItemDto, gate: { id: string }, trigger?: HTMLElement | null) => {
    setGateTarget({ itemId: item.id, gateId: gate.id, opener: trigger ?? null })
  }, [])
  const closeGate = useCallback(() => {
    setGateTarget((current) => {
      const opener = current?.opener
      if (opener?.isConnected && opener.getClientRects().length) {
        requestAnimationFrame(() => opener.focus({ preventScroll: true }))
      }
      return null
    })
  }, [])
  const activeGateItem = useMemo(() => (gateTarget
    ? boardItems.find((item) => item.id === gateTarget.itemId) ?? null
    : null), [boardItems, gateTarget])
  const activeGateModel = useMemo(() => {
    if (!activeGateItem || !gateTarget) return null
    return findGateModel(activeGateItem, view.gates.filter((gate) => gate.id === gateTarget.gateId))
  }, [activeGateItem, gateTarget, view.gates])
  useEffect(() => {
    if (gateTarget && !activeGateModel) setGateTarget(null)
  }, [gateTarget, activeGateModel])

  const runAction = useCallback((item: WorkItemDto, action: CardAction, text?: string) => {
    // SA-62 W0 rework: the session clarify card carries no kernel task id; its
    // context binds the real gate id so resolveGate is the only outbound path.
    const context = sessionActionContext(item, view.gates, action)
    // SA-38 rework: the peek 「补充说明…」 sheet converts sheet → followup with typed text.
    void execute({ action, context, commandId: '', text }).catch(() => undefined)
  }, [view.gates, execute])

  const proj = useMemo(() => buildMissionProjection(view.items, 'all', searchQuery), [view.items, searchQuery])
  // Kernel hook: view row filter + project grouping narrow the card rows; column semantics stay Pivot.
  const viewItems = useMemo(() => {
    const filter = WORK_VIEW_META[activeView].filter
    let items = boardItems
    if (filter && filter !== 'all') items = items.filter((item) => classifyBucket(item, view.gates) === filter)
    if (activeProjectId) {
      const project = activeProjectId.replace(/^project:/, '')
      items = items.filter((item) => item.repo?.trim() === project)
    }
    return items
  }, [boardItems, activeView, activeProjectId, view.gates])
  const viewProj = useMemo(() => buildMissionProjection(viewItems, 'all', searchQuery, view.gates), [viewItems, searchQuery, view.gates])
  const filter = WORK_VIEW_META[activeView].filter
  const project = activeProjectId?.replace(/^project:/, '') ?? null
  const todos = useBoardTodos({
    sessionId: view.sessionId, project, searchQuery, items: view.items, messages: view.messages,
    openComposer: requestGlobalDispatch,
  })
  const taskIds = useMemo(() => new Set(view.items.map(item => item.id)), [view.items])
  const initialSnapshot = view.connected ? undefined : view.initialSnapshot
  const filtered = !!project || activeView !== 'all_issues' || !!searchQuery.trim()
  const emptyTasks = viewProj.sections.every(section => !section.items.length)
  const visibleSections = useMemo(() => {
    const tracks = boardTracks(viewProj, view.gates, todos.rows.length, filter)
    // Keep the local section separate while the first snapshot establishes its session.
    return initialSnapshot ? tracks.filter(section => section.id === 'todo') : tracks
  }, [viewProj, view.gates, todos.rows.length, filter, initialSnapshot])
  const lanes = useMemo(() => laneMap(visibleSections, archivedCollapsed), [visibleSections, archivedCollapsed])
  const failures = viewProj.archived.items.filter(item => item.state === 'failed').length
  const boardStatus = initialSnapshot === 'loading' ? 'loading'
    : !view.connected ? 'offline'
      : view.activityResyncing ? 'resyncing'
        : view.paused ? 'paused' : 'online'
  const dispatchLabel = boardStatus === 'loading' ? '正在读取'
    : boardStatus === 'offline' || boardStatus === 'paused' ? '打开对话' : '新建任务'
  useEffect(() => {
    if (isCompact) boardRef.current?.scrollTo({ top: 0 })
  }, [activeView, activeProjectId, searchQuery, isCompact])
  const { sections, columnOrder, visibleOrder, drag, settlingId, settleToken, settleRef, dropSlot, slotShift, consumeDragged, startColumnDrag, moveColumnDrag, endColumnDrag, onColumnKeyDown }
    = useBoardColumns(visibleSections, boardRef, !!isCompact)

  const workOptions = {
    connected: view.connected,
    initialLoading: initialSnapshot === 'loading',
    paused: shellChrome?.paused ?? false,
    onlineWorkers: shellChrome?.onlineWorkers ?? 0,
    workerTotal: shellChrome?.workerTotal ?? 0,
    workerHeartbeat: shellChrome?.workerHeartbeat,
    onOpenExecutors: () => mission?.onOpenSettingsPane('executors'),
    notesOpen: mission?.notesOpen,
    notesText: mission?.notesText,
    onToggleNotes: mission?.onToggleNotes,
    onNotesTextChange: mission?.onNotesTextChange,
    onSendNotesToComposer: mission?.onSendNotesToComposer,
    onTogglePause: shellChrome?.onTogglePause,
  }
  const stage = (
    <div className="mission-stage" data-mission-control-stage ref={stageRef} data-desktop-board={desktop || undefined} data-board-state={boardStatus} data-right-drawer={globalDrawerOpen && !selectedItem ? 'global' : undefined}>
      {/* space-panel.tsx / work-panel.tsx: real 视图 + 项目 tree, dispatch at the bottom. */}
      {panel.open && <div className="mobile-panel-backdrop" aria-hidden onClick={panel.dismiss} />}
      <WorkPanel
        viewsOpen={viewsOpen}
        onOpenSearch={sidebarVisible ? launchSearch : undefined}
        workOptions={sidebarVisible ? workOptions : undefined}
        onOpenDispatch={openFullDispatch}
        onViewsOpenChange={setViewsOpen}
        mobileOpen={panel.open}
        onCloseMobile={panel.dismiss}
        connected={view.connected}
        initialLoading={initialSnapshot === 'loading'}
        onSendMessage={dispatch.sendMessage}
        items={view.items}
        counts={boardCounts}
        projection={proj}
        activeView={activeView}
        onSelectView={(key) => { panel.dismiss(); setActiveProjectId(null); setActiveView(key); setArchivedCollapsed(false) }}
        activeProjectId={activeProjectId}
        onSelectProject={(id) => { panel.dismiss(); setActiveProjectId(id); setActiveView('all_issues'); setArchivedCollapsed(false) }}
        onOpenDetail={item => { panel.dismiss(); openTask(item) }}
        peekedId={selectedId}
        mission={mission}
      />

      <div
        className="mission-page"
        inert={panel.open || !!mission?.searchOpen || (!!isCompact && isSessionPeek)}
        onClick={(event) => {
          if (event.defaultPrevented || event.button !== 0 || consumeDragged()) return
          if ((!selectedItem && !globalDrawerOpen) || gateTarget || mission?.searchOpen) return
          const target = event.target as HTMLElement | null
          if (!target || !isBlankBoardClick(target, event.currentTarget)) return
          if (selectedItem) closeTask()
          else if (globalDrawerOpen) closeGlobalDrawer()
        }}
      >
        {/* Desktop uses the visible Work sidebar; compact widths retain access here. */}
        <PageHeader
          primaryAction={
            <button type="button" className="board-dispatch" data-board-dispatch disabled={initialSnapshot === 'loading'}
              aria-label={dispatchLabel} title={dispatchLabel}
              onClick={event => openFullDispatch(event.currentTarget)}>
              {boardStatus === 'loading' ? <LoaderCircle className="board-spinner" size={16} aria-hidden="true" />
                : <Plus size={17} aria-hidden="true" />}
              <span>{dispatchLabel}</span>
            </button>
          }
          viewPickerAvailable={!sidebarVisible || !viewsOpen || !!activeProjectId}
          onOpenPanel={panel.show}
          panelOpen={panel.open}
          sidebarVisible={sidebarVisible}
          onOpenSearch={launchSearch}
          title={activeProjectId?.replace(/^project:/, '') ?? (activeView === 'all_issues' ? '全部任务' : WORK_VIEW_META[activeView].label)}
          counts={boardCounts}
          onFilter={(key) => { setActiveProjectId(null); setActiveView(key); setArchivedCollapsed(false) }}
          {...workOptions}
        />
        {searchQuery.trim() && <button type="button" className="mobile-board-query" aria-label={`搜索「${searchQuery.trim()}」，清除任务筛选`} onClick={() => onSearchChange('')}>
          <span>搜索「{searchQuery.trim()}」</span><X size={16} aria-hidden="true" />
        </button>}
        <div className="scroll">
          <div className={`wall ${view.connected || initialSnapshot === 'loading' ? '' : 'is-stale'}`}>
            {initialSnapshot === 'loading' ? (
              <div className="offline-bar" role="status" data-mission-loading>
                <LoaderCircle className="offline-bar__icon board-spinner" size={16} aria-hidden="true" />
                <span>正在读取任务…</span>
              </div>
            ) : !view.connected ? (
              <div className="offline-bar" role="status" data-mission-offline>
                <WifiOff className="offline-bar__icon" size={16} aria-hidden="true" />
                <span>{view.error?.includes('登录') ? <><strong>未登录</strong> — {view.error}</> : <><strong>控制面未连接</strong> — 暂不可发送或派发任务。
                  {initialSnapshot === 'failed' ? '未能读取任务。' : '看板保留上次同步的记录。'}</>}
                </span>
                <Button onClick={dispatch.retryConnect}>重新连接</Button>
              </div>
            ) : view.activityResyncing ? (
              <div className="board-notice" role="status" data-mission-resync>
                <RefreshCw className="board-notice__icon" size={16} aria-hidden="true" />
                <span>正在重新同步任务，当前显示上次同步的记录。</span>
              </div>
            ) : emptyTasks ? (
              <div className="board-notice" data-mission-empty={filtered ? 'filtered' : 'all'}>
                <Inbox className="board-notice__icon" size={16} aria-hidden="true" />
                {filtered ? <>
                  <span role="status">没有符合筛选条件的任务。</span>
                  <Button onClick={() => {
                    setActiveProjectId(null)
                    setActiveView('all_issues')
                    setArchivedCollapsed(false)
                    onSearchChange('')
                  }}>查看全部任务</Button>
                </> : <>
                  <span role="status">{view.paused ? '暂无任务。恢复接收新任务后，可在对话中提出需求。'
                    : view.activeTurnId ? '正在处理消息，创建的任务会显示在这里。'
                    : '暂无任务。向 Super Agent 提出需求，创建的任务会显示在这里。'}</span>
                  <Button onClick={event => openFullDispatch(event.currentTarget)}>打开对话</Button>
                </>}
              </div>
            ) : null}

            {/* board-view.tsx: flex flex-1 min-h-0 gap-4 overflow-x-auto p-2 + trailing peek spacer. */}
            {sections.length > 1 && <nav className="board-shortcuts" aria-label="跳转到看板分组">
              {sections.map(section => <button key={section.id} type="button" data-board-jump={section.id}
                onClick={() => {
                  const column = boardRef.current?.querySelector<HTMLElement>(`[data-mission-column-id="${section.id}"]`)
                  column?.querySelector<HTMLElement>('.col__grip')?.focus({ preventScroll: true })
                  column?.scrollIntoView({ block: 'start', inline: 'nearest' })
                }}>
                {section.id === 'attention' ? '待处理' : section.title}
                {(section.id !== 'todo' || todos.ready) && <span>{boardTrackCount(section)}</span>}
                {section.id === 'completed' && failures > 0 && <span className="board-danger">失败 {failures}</span>}
              </button>)}
            </nav>}
            <BoardTransitions board={boardRef} lanes={lanes} connected={boardCurrent} dragging={!!drag} reduce={reduce}
              scope={JSON.stringify([view.sessionId, view.snapshotRevision, activeView, activeProjectId, searchQuery, columnOrder, isCompact])}>
            <LayoutGroup id="mission-board">
              <div className="board" ref={boardRef} onFocusCapture={event => {
                const board = event.currentTarget
                if (!desktop || filter !== 'all' || !board.closest('[data-task-board-docked]')) return
                const column = event.target.closest<HTMLElement>('[data-mission-column-id]')
                if (column && board.contains(column)) exposeFocusedColumn(board, column)
              }} onClick={event => {
                if (drag || selectedItem || globalDrawerOpen) return
                // Header and + share the same one-shot alignment as a card.
                const target = event.target as HTMLElement
                if (isCompact || !target.closest('header') || target.closest('.col__grip, [data-mission-card-id]')) return
                const column = target.closest<HTMLElement>('[data-mission-column-id]')
                const board = event.currentTarget
                if (column) requestAnimationFrame(() => {
                  if (board.contains(column)) revealColumn(board, column, !!reduce)
                })
              }} data-mission-board data-column-dragging={drag ? 'true' : undefined} data-mission-filter={filter ?? 'all'} data-mission-column-order={visibleOrder.join(',')}>
                {drag && dropSlot ? (
                  <div
                    className="board__drop-slot"
                    aria-hidden="true"
                    data-mission-drop-slot={drag.targetIndex}
                    style={isCompact
                      ? { height: dropSlot.size, transform: `translate3d(0, ${dropSlot.pos}px, 0)` }
                      : { width: dropSlot.size, transform: `translate3d(${dropSlot.pos}px, 0, 0)` }}
                  />
                ) : null}
                {sections.map((section, index) => {
                  const dragging = drag?.id === section.id
                  const settling = !drag && settlingId === section.id
                  const sourceIndex = drag ? visibleOrder.indexOf(drag.id) : -1
                  const dropLine = !!drag && drag.targetIndex === index && index !== sourceIndex
                  const dropSlot = !!drag && drag.targetIndex === index
                  const shift = slotShift(index)
                  return (
                    <BoardColumnMotion
                      key={section.id}
                      id={section.id}
                      className={`col-wrap${dragging ? ' is-dragging' : ''}${settling ? ' is-settling' : ''}${dropSlot ? ' is-drop-slot' : ''}`}
                      dragActive={!!drag}
                      dragging={dragging}
                      settling={settling}
                      shift={shift}
                      vertical={!!isCompact}
                      reduce={!!reduce}
                      settleToken={settleToken}
                      settleRef={settleRef}
                    >
                      {dropLine && !isCompact && reduce ? <div className="board__drop-line" aria-hidden="true" data-mission-drop-line={index} /> : null}
                      <MissionBoardColumn
                        desktop={desktop}
                        section={section}
                        gates={view.gates}
                        connected={boardCurrent}
                        draftsReady={todos.ready}
                        focused={keyboardColumn === section.id}
                        dragging={dragging}
                        dropTarget={dropSlot && !dragging}
                        onHeadPointerDown={(event) => startColumnDrag(section.id, event)}
                        onGripPointerDown={(event) => startColumnDrag(section.id, event)}
                        onGripPointerMove={moveColumnDrag}
                        onGripPointerUp={event => endColumnDrag(event.type === 'pointercancel')}
                        onGripKeyDown={(event) => onColumnKeyDown(section.id, event)}
                        onGripFocus={() => setKeyboardColumn(section.id)}
                        single={sections.length === 1}
                        draftList={section.id === 'todo' ? <TodoColumnBody desktop={desktop} key={JSON.stringify([view.sessionId, project])}
                          todos={todos} project={project} searching={!!searchQuery.trim()} taskIds={taskIds}
                          onOpenTask={id => {
                            const item = view.items.find(row => row.id === id)
                            if (item) openTask(item)
                          }} /> : undefined}
                        archiveCollapsed={archivedCollapsed}
                        toggleArchive={() => setArchivedCollapsed(value => !value)}
                        onOpenDetail={openTask}
                        onOpenGate={openGate}
                        onPriority={dispatch.setTaskPriority}
                        peekedId={selectedId}
                      />
                    </BoardColumnMotion>
                  )
                })}

              </div>
            </LayoutGroup>
            </BoardTransitions>
          </div>
        </div>
      </div>

      {/* SA-42 D: Existing SearchCommand, shared by both toolbar positions and ⌘K. */}
      <SearchCommand
        open={mission?.searchOpen ?? false}
        query={searchQuery}
        onQueryChange={onSearchChange}
        onClose={closeSearch ?? ignoreSearch}
        returnFocus={searchReturnFocus}
        onAfterClose={forgetSearchOpener}
        items={view.items}
        onOpenDetail={item => openTask(item, searchReturnFocus())}
      />

      <AnimatePresence initial={false}>
      {selectedItem && isSessionPeek && sessionGate ? (
        <SessionGatePeek
          key={`session-gate-peek:${sessionGate.id}`}
          item={selectedItem}
          gate={sessionGate}
          compact={isCompact}
          connected={view.connected}
          onClose={closeTask}
          onRunAction={(action, text) => runAction(selectedItem, action, text)}
        />
      ) : null}
      </AnimatePresence>

      {activeGateItem && activeGateModel && (
        <GateDecisionDialog
          key={`gate-dialog:${activeGateModel.gate.id}`}
          item={activeGateItem}
          model={activeGateModel}
          gates={view.gates}
          connected={view.connected}
          onSubmit={execute}
          onClose={closeGate}
          onOpenTask={activeGateModel.isSession ? undefined : () => {
            const targetItem = activeGateItem
            const opener = gateTarget?.opener
            setGateTarget(null)
            showTask(targetItem, opener)
          }}
        />
      )}
    </div>
  )
  /* P0: the side peek is the structured chat dialog.
   * ChatHost owns the three layers (global → one task → worker sheet) and
   * reads only kernel events. The board stage stays its `page` child. */

  return (
    <OrcaChatHost
      key={view.sessionId}
      todos={todos}
      state={view}
      globalOpen={globalDrawerOpen}
      layout={isCompact ? 'float' : 'dock'}
      onOpenExecutors={mission && (() => mission.onOpenSettingsPane('executors'))}
      runResultAction={dispatch.runResultAction}
      onAction={execute}
      onOpenTask={openTask}
      transport={transport}
      workLookupActivity={mission?.workLookupActivity}
      turnStatus={mission?.turnStatus}
      savePreference={dispatch.savePreference}
      onSend={send}
      onClose={closeGlobalDrawer}
      onReconnect={dispatch.retryConnect}
      onStop={async turnId => { await dispatch.stopTurn(turnId) }}
      selectedItem={selectedItem && !isSessionPeek ? selectedItem : null}
      onClearSelection={closeTask}
    >
      {stage}
    </OrcaChatHost>
  )
}
