/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionControlStage.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:898 (data-act="cancel")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type FocusEvent, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { LayoutGroup } from 'motion/react'
import type { CardAction, CardActionRequest, MessageDto, MessageSubmissionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { KernelTransport } from '../../lib/transport'
import { Markdown } from '../../lib/markdown'
import type { ScreenProps } from '../../registry/types'
import { Button, PivotMark } from '../../ui/primitives'
import { actionContext, openGateFor } from './cardActions'
import { CopyButton } from './CopyButton'
import { MissionBoardColumn } from './MissionBoardColumn'
import { BoardSubbar } from './BoardSubbar'
import { MissionComposer } from './MissionComposer'
import { MissionTaskModal } from './MissionTaskModal'
import { TakeoverPanel } from './TakeoverPanel'
import { buildMissionProjection, type ColumnSection, type MissionBoardColumnId } from './missionProjection'
import { columnLayoutTransition, motion, useReduceMotion } from './boardMotion'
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

function taskRefOf(message: MessageDto): string | null {
  for (const block of message.blocks) {
    if (block.kind === 'task_ref' && typeof block.task_id === 'string') return block.task_id
  }
  return null
}

export default function MissionControlStage({ view, dispatch, openWorkbench, runCardAction, mission }: ScreenProps) {
  const transport = useMemo(() => new KernelTransport(), [])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [streamOpen, setStreamOpen] = useState(false)
  const [archiveOpen, setArchiveOpen] = useState(false)
  const [failedSubmission, setFailedSubmission] = useState<MessageSubmissionDto | null>(null)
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
    setSelectedId(item.id)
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
      setFailedSubmission(submission)
      throw cause
    }
  }, [dispatch])
  const retryFailed = useCallback(() => {
    const submission = failedSubmission
    if (!submission) return
    setFailedSubmission(null)
    void send(submission).catch(() => undefined)
  }, [failedSubmission, send])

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
    void execute({ action, context, commandId: '' }).catch(() => undefined)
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
    <div className="mission-stage" data-mission-control-stage onFocusCapture={handleTaskFocus}>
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
                      archiveOpen={archiveOpen}
                      onToggleArchive={() => setArchiveOpen((value) => !value)}
                      focused={keyboardColumn === section.id}
                      dragging={dragging}
                      dropTarget={dropSlot && !dragging}
                      onGripPointerDown={(event) => startColumnDrag(section.id, event)}
                      onGripPointerMove={moveColumnDrag}
                      onGripPointerUp={() => endColumnDrag(false)}
                      onGripKeyDown={(event) => onColumnKeyDown(section.id, event)}
                      onGripFocus={() => setKeyboardColumn(section.id)}
                      onRunAction={runAction}
                      onOpenDetail={openTask}
                      onEnterWalker={enterWalker}
                    />
                  </motion.div>
                )
              })}
            </div>
          </LayoutGroup>
        </div>
      </div>

      {takeover ? (
        <TakeoverPanel item={takeover.item} walkers={takeover.walkers} transport={transport} onClose={closeTakeover} />
      ) : null}

      <div className="dock-wrap" ref={dockRef}>
        <Turnbar messages={view.messages} items={view.items} activeTurnStatus={view.activeTurnStatus} lastTurnStatus={view.lastTurnStatus} open={streamOpen} onToggle={() => setStreamOpen((value) => !value)} onOpenDetail={openTask} />
        <div className={`dock ${streamOpen ? 'is-open' : ''}`}>
          <ConversationStream messages={view.messages} items={view.items} activeTurnStatus={view.activeTurnStatus} lastTurnStatus={view.lastTurnStatus} onRetry={retryFailed} onBottom={() => {
            const node = dockRef.current?.querySelector('.stream')
            node?.scrollTo({ top: node.scrollHeight, behavior: 'smooth' })
          }} />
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
          />
        </div>
      </div>

      {selectedItem ? (
        <MissionTaskModal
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
          onRunAction={(action, text) => runAction(selectedItem, action, text)}
          revision={selectedStamp}
        />
      ) : null}
    </div>
  )
}

function turnStatusText(status: MessageDto['status']): string {
  if (status === 'pending') return '已排队·将在当前任务内发送'
  if (status === 'processing') return '运行中·下一条指令将排队'
  if (status === 'done') return '已完成'
  if (status === 'aborted') return '已中止'
  return '处理失败'
}

function Turnbar({ messages, items, activeTurnStatus, lastTurnStatus, open, onToggle, onOpenDetail }: {
  readonly messages: readonly MessageDto[]
  readonly items: readonly WorkItemDto[]
  readonly activeTurnStatus: 'pending' | 'processing' | null
  readonly lastTurnStatus: { turnId: string; status: MessageDto['status'] } | null
  readonly open: boolean
  readonly onToggle: () => void
  readonly onOpenDetail: (item: WorkItemDto) => void
}) {
  const latest = messages.filter((message) => message.role === 'user').slice(-1)[0]
  const status = !latest
    ? null
    : activeTurnStatus
      ? activeTurnStatus === 'processing' ? '运行中·下一条指令将排队' : '已排队·将在当前任务内发送'
      : lastTurnStatus && lastTurnStatus.turnId === latest.turn_id
        ? turnStatusText(lastTurnStatus.status)
        : turnStatusText(latest.status)
  const text = latest ? latest.text || '（仅附件）' : '还没有回合，在下方直接提问或下发任务'
  const ref = latest ? taskRefOf(latest) : null
  const target = ref ? items.find((item) => item.id === ref) : undefined
  const busy = activeTurnStatus !== null
  return (
    <div className="turnbar">
      <span className="turnbar__glyph">{busy ? <span className="spinner" aria-hidden="true" /> : <PivotMark />}</span>
      <span className="turnbar__text" title={status ? `${text} · ${status}` : text}>{text}</span>
      {status ? <span className="turnbar__status">{status}</span> : null}
      {target ? <button type="button" className="turnbar__task" title="打开此任务的对话" onClick={() => onOpenDetail(target)}>#{target.goal}</button> : null}
      {/* The dock only shows GLOBAL turn log; the task-internal dialogue lives in MissionTaskModal. */}
      <button type="button" className="turnbar__toggle" aria-expanded={open} aria-label={open ? '收起全局流水' : '展开全局流水'} onClick={onToggle}>
        <span>{open ? '收起全局流水' : '展开全局流水'}</span>
      </button>
    </div>
  )
}

function ConversationStream({ messages, items, onRetry, onBottom, activeTurnStatus, lastTurnStatus }: {
  readonly messages: readonly MessageDto[]
  readonly items: readonly WorkItemDto[]
  readonly onRetry: () => void
  readonly onBottom: () => void
  readonly activeTurnStatus: 'pending' | 'processing' | null
  readonly lastTurnStatus: { turnId: string; status: MessageDto['status'] } | null
}) {
  const turns = useMemo(() => {
    const groups = new Map<string, MessageDto[]>()
    for (const message of messages) {
      const key = message.turn_id ?? message.id
      const group = groups.get(key)
      if (group) group.push(message)
      else groups.set(key, [message])
    }
    return [...groups.values()].slice(-12)
  }, [messages])
  if (turns.length === 0) return null
  const failed = messages.some((message) => message.role === 'user' && message.status === 'failed')
  return (
    <div className="stream" data-mission-messages>
      {turns.map((turn) => {
        const user = turn.find((message) => message.role === 'user')
        const replies = turn.filter((message) => message.role === 'assistant')
        const ref = user ? taskRefOf(user) : null
        const target = ref ? items.find((item) => item.id === ref) : undefined
        const turnId = turn[0].turn_id ?? turn[0].id
        const terminal = lastTurnStatus?.turnId === turnId ? lastTurnStatus.status : null
        const done = !activeTurnStatus && (terminal === 'done' || replies.every((reply) => reply.status === 'done'))
        return (
          <div key={turn[0].id} className="turn" data-turn-id={turnId}>
            <div className="chat-content-lane">
              {user ? (
                <div className="turn__user">
                  <div className="turn__bubble" data-user-message-bubble="">{user.text || '（仅附件）'}</div>
                  {target ? <span className="turn__refs"><span className="chip">接续 #{target.id}</span></span> : null}
                  <div className={`turn__receipt ${user.status === 'failed' ? 'is-error' : ''}`}>{turnStatusText(user.status)}</div>
                </div>
              ) : null}
              {replies.map((reply) => (
                <div key={reply.id} className="turn__reply" data-assistant-row>
                  <span className="sr-only">助手</span>
                  <Markdown className="chat-markdown" text={reply.text} />
                  {done && reply.text.trim() ? (
                    <div className="turn__meta" data-assistant-meta>
                      <CopyButton className="turn__copy" text={reply.text} />
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          </div>
        )
      })}
      {failed ? <div className="turn__retry"><button type="button" className="pivot-btn" onClick={onRetry}>用同一提交身份重试</button></div> : null}
      <button type="button" className="stream__bottom" onClick={onBottom}>↓ 回到底部</button>
    </div>
  )
}
