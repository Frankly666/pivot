/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionControlStage.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:898 (data-act="cancel")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type FocusEvent } from 'react'
import { LayoutGroup } from 'motion/react'
import type { CardAction, CardActionRequest, MessageDto, MessageSubmissionDto, WalkerDto, WorkItemDto } from '../../contracts/api'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { Button, PivotMark } from '../../ui/primitives'
import { actionContext, openGateFor } from './cardActions'
import { MissionBoardColumn } from './MissionBoardColumn'
import { MissionComposer } from './MissionComposer'
import { MissionTaskModal } from './MissionTaskModal'
import { TakeoverPanel } from './TakeoverPanel'
import { buildMissionProjection, type MissionFilter } from './missionProjection'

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
  // idle | chooser | panel: the takeover panel lives in the main area, never in the 320×240 card host.
  const [takeover, setTakeover] = useState<{ item: WorkItemDto; walkers: readonly WalkerDto[] } | null>(null)
  const taskTriggerRef = useRef<HTMLElement | null>(null)
  const wallRef = useRef<HTMLDivElement>(null)
  const dockRef = useRef<HTMLDivElement>(null)
  const filter: MissionFilter = mission?.filter ?? 'all'
  const searchQuery = mission?.searchQuery ?? ''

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

  const proj = useMemo(() => buildMissionProjection(view.items, filter, searchQuery), [view.items, filter, searchQuery])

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

          <LayoutGroup id="mission-board">
            <div className="board" data-mission-board data-mission-filter={filter}>
              {proj.sections.map((section) => (
                <MissionBoardColumn
                  key={section.bucket}
                  section={section}
                  gates={view.gates}
                  connected={view.connected}
                  onRunAction={runAction}
                  onOpenDetail={openTask}
                  onEnterWalker={enterWalker}
                />
              ))}
            </div>

            {filter === 'all' || filter === 'archived' ? (
              <div className="archive-fold" data-mission-archive-fold>
                <button type="button" className="archive-fold__toggle" aria-expanded={archiveOpen} onClick={() => setArchiveOpen((value) => !value)}>
                  <span>归档</span>
                  <span className="archive-fold__count">{proj.archived.items.length}</span>
                  <span>{archiveOpen ? '收起' : '展开'}</span>
                </button>
                {archiveOpen ? (
                  <div className="archive-fold__body">
                    <MissionBoardColumn
                      section={{ bucket: 'archived', title: '已归档', items: proj.archived.items }}
                      gates={view.gates} connected={view.connected} onRunAction={runAction} onOpenDetail={openTask} onEnterWalker={enterWalker}
                    />
                  </div>
                ) : null}
              </div>
            ) : null}
          </LayoutGroup>
        </div>
      </div>

      {takeover ? (
        <TakeoverPanel item={takeover.item} walkers={takeover.walkers} transport={transport} onClose={closeTakeover} />
      ) : null}

      <div className="dock-wrap" ref={dockRef}>
        <Turnbar messages={view.messages} items={view.items} activeTurnStatus={view.activeTurnStatus} lastTurnStatus={view.lastTurnStatus} open={streamOpen} onToggle={() => setStreamOpen((value) => !value)} onOpenDetail={openTask} />
        <div className={`dock ${streamOpen ? 'is-open' : ''}`}>
          <ConversationStream messages={view.messages} items={view.items} onRetry={retryFailed} onBottom={() => {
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
      {target ? <button type="button" className="turnbar__task" title="定位到任务卡" onClick={() => onOpenDetail(target)}>#{target.goal}</button> : null}
      <button type="button" className="turnbar__toggle" aria-expanded={open} aria-label={open ? '收起对话' : '展开对话'} onClick={onToggle}>
        <span>{open ? '收起对话' : '展开对话'}</span>
      </button>
    </div>
  )
}

function ConversationStream({ messages, items, onRetry, onBottom }: {
  readonly messages: readonly MessageDto[]
  readonly items: readonly WorkItemDto[]
  readonly onRetry: () => void
  readonly onBottom: () => void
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
        return (
          <div key={turn[0].id} className="turn" data-turn-id={turn[0].turn_id ?? turn[0].id}>
            {user ? (
              <div className="turn__user">
                <div className="turn__bubble">{user.text || '（仅附件）'}</div>
                {target ? <span className="turn__refs"><span className="chip">接续 #{target.id}</span></span> : null}
                <div className={`turn__receipt ${user.status === 'failed' ? 'is-error' : ''}`}>{turnStatusText(user.status)}</div>
              </div>
            ) : null}
            {replies.map((reply) => <div key={reply.id} className="turn__reply">{reply.text}</div>)}
          </div>
        )
      })}
      {failed ? <div className="turn__retry"><button type="button" className="pivot-btn" onClick={onRetry}>用同一提交身份重试</button></div> : null}
      <button type="button" className="stream__bottom" onClick={onBottom}>↓ 回到底部</button>
    </div>
  )
}
