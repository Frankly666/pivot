import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type FocusEvent } from 'react'
import type { CardAction, CardActionRequest, GateDto, MessageDto, MessageSubmissionDto, WorkItemDto } from '../../contracts/api'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { Button, PivotMark } from '../../ui/primitives'
import { CardActionBar } from '../../ui/CardActionBar'
import { actionContext, openGateFor } from './cardActions'
import { MissionBoardColumn } from './MissionBoardColumn'
import { MissionComposer } from './MissionComposer'
import { MissionTaskModal } from './MissionTaskModal'
import { buildMissionProjection, type MissionFilter } from './missionProjection'
import { useCardDrafts } from './useCardDrafts'

function taskRefOf(message: MessageDto): string | null {
  for (const block of message.blocks) {
    if (block.kind === 'task_ref' && typeof block.task_id === 'string') return block.task_id
  }
  return null
}

/** Clarify gates raised by the router itself carry no task; they stay as a banner above the wall.
 *  Both blocks are always in the DOM and CSS picks one: wide screens show the full question with its
 *  answer field, a phone shows a one-row bar that expands on tap so the task stream keeps the first screen. */
function TasklessClarifyBanner({ gate, connected, onRun }: { readonly gate: GateDto; readonly connected: boolean; readonly onRun: (action: CardAction, text?: string) => void }) {
  const [open, setOpen] = useState(false)
  const question = String(gate.payload.question ?? '请补充信息')
  const actions: readonly CardAction[] = [{ id: 'gate:answer', kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '回答这个问题…', required: true } }]
  return (
    <div className="mission-clarify" data-clarify-gate={gate.id} data-clarify-open={open ? 'true' : 'false'}>
      <button type="button" className="mission-clarify__bar" aria-expanded={open} onClick={() => setOpen(true)}>
        <span className="dot" data-state="attention" aria-hidden="true" />
        <strong>等待回答</strong>
        <span className="mission-clarify__question">{question}</span>
        <span className="mission-clarify__cta">回答</span>
      </button>
      <div className="mission-clarify__full">
        <strong className="mission-clarify__title">等待回答</strong>
        <p className="card__summary">{question}</p>
        <CardActionBar actions={actions} context={{ taskId: null, gateId: gate.id, decision: 'answer' }} disabled={!connected} inline labelled onRun={onRun} />
        <button type="button" className="mission-clarify__collapse" onClick={() => setOpen(false)}>收起</button>
      </div>
    </div>
  )
}

export default function MissionControlStage({ view, dispatch, openWorkbench, runCardAction, mission }: ScreenProps) {
  const transport = useMemo(() => new KernelTransport(), [])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [streamOpen, setStreamOpen] = useState(false)
  const taskTriggerRef = useRef<HTMLElement | null>(null)
  const wallRef = useRef<HTMLDivElement>(null)
  const dockRef = useRef<HTMLDivElement>(null)
  const drafts = useCardDrafts()
  const filter: MissionFilter = mission?.filter ?? 'all'
  const searchQuery = mission?.searchQuery ?? ''

  const openTask = useCallback((item: WorkItemDto) => {
    taskTriggerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setSelectedId(item.id)
  }, [])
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
  const send = useCallback((submission: MessageSubmissionDto) => dispatch.sendMessage(submission), [dispatch])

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
    const submission = drafts.begin(item.id, (text ?? '').trim())
    void execute({ action, context, commandId: submission.client_message_id, text: submission.text })
      .then(() => drafts.succeed(item.id))
      .catch((cause: unknown) => drafts.fail(item.id, submission, cause instanceof Error ? cause.message : '发送失败'))
  }, [view.gates, execute, drafts])

  const runGateAction = useCallback((gate: GateDto, action: CardAction, text?: string) => {
    void execute({ action, context: { taskId: gate.task_id, gateId: gate.id, decision: 'answer' }, commandId: '', text }).catch(() => undefined)
  }, [execute])

  useEffect(() => {
    const wall = wallRef.current
    const dock = dockRef.current
    if (!wall || !dock || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => { wall.style.setProperty('--dock-h', `${dock.offsetHeight}px`) })
    observer.observe(dock)
    return () => observer.disconnect()
  }, [])

  const proj = useMemo(() => buildMissionProjection(view.items, filter, searchQuery), [view.items, filter, searchQuery])
  const tasklessClarify = view.gates.filter((gate) => gate.kind === 'clarify' && gate.state === 'open' && gate.task_id === null)
  const anyEmpty = proj.sections.some((section) => section.items.length === 0)
  const filled = proj.sections.filter((section) => section.items.length > 0).length
  const total = view.items.length
  const attention = (mission?.counts.attention ?? proj.counts.attention)
  const subtitle = total === 0
    ? '还没有任务，在下方直接说要做什么。'
    : attention > 0
      ? `${total} 项任务有序推进，只有 ${attention} 项需要你。`
      : `${total} 项任务有序推进，暂时没有需要你拍板的。`

  return (
    <div className="mission-stage" data-mission-control-stage onFocusCapture={handleTaskFocus}>
      <div className="scroll" ref={wallRef}>
        <div className={`wall ${view.connected ? '' : 'is-stale'}`}>
          <div className="wall-head">
            <div className="wall-head__main">
              <h1 className="wall-head__title">把注意力，留给重要的决定。</h1>
              <p className="wall-head__sub">{subtitle}</p>
            </div>
            <p className="wall-head__aside">个人工作空间</p>
          </div>

          {!view.connected ? (
            <div className="offline-bar" role="status" data-mission-offline>
              <span className="dot" data-state="archived" aria-hidden="true" />
              <span><strong>控制面未连接</strong> · 下面是你断开前最后看到的内容，状态可能已过时。</span>
              <Button onClick={dispatch.retryConnect}>重新连接</Button>
            </div>
          ) : null}

          {tasklessClarify.map((gate) => <TasklessClarifyBanner key={gate.id} gate={gate} connected={view.connected} onRun={(action, text) => runGateAction(gate, action, text)} />)}

          {total === 0 ? (
            <div className="mission-empty" data-super-empty>
              <span className="mission-empty__mark"><PivotMark /></span>
              <h1>有什么交给我处理？</h1>
              <p>直接提问当场回答；后台工作任务自动排队执行，需要拍板时回到这里。</p>
            </div>
          ) : (
            <div
              className={`board ${proj.sections.length === 3 ? 'is-three' : ''} ${anyEmpty ? 'has-empty' : ''} ${filled === 1 && proj.sections.length === 3 ? 'has-one' : ''} ${filter !== 'all' ? 'is-filtered' : ''}`}
              style={{ '--cols': proj.sections.length } as CSSProperties}
              data-mission-board
            >
              {proj.sections.map((section) => (
                <MissionBoardColumn
                  key={section.bucket}
                  section={section}
                  gates={view.gates}
                  connected={view.connected}
                  drafts={drafts.states}
                  onDraftChange={drafts.setDraft}
                  onRunAction={runAction}
                  onOpenDetail={openTask}
                  resolveHref={(href) => transport.resolveHref(href)}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="dock-wrap" ref={dockRef}>
        <Turnbar messages={view.messages} items={view.items} activeTurnStatus={view.activeTurnStatus} lastTurnStatus={view.lastTurnStatus} open={streamOpen} onToggle={() => setStreamOpen((value) => !value)} onOpenDetail={openTask} />
        <div className={`dock ${streamOpen ? 'is-open' : ''}`}>
          <ConversationStream messages={view.messages} items={view.items} />
          <MissionComposer
            connected={view.connected}
            activeTurnId={view.activeTurnId}
            activeTurnStatus={view.activeTurnStatus}
            dispatchedTurnId={view.dispatchedTurnId}
            lastTurnStatus={view.lastTurnStatus}
            seedText={mission?.seedText ?? ''}
            seedRevision={mission?.seedRevision ?? 0}
            tasks={view.items}
            settings={view.settings}
            transport={transport}
            onUpload={(file, name, signal) => transport.uploadAttachment(file, name, signal)}
            onSend={send}
            onStop={dispatch.stopTurn}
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
          settings={view.settings}
          activeTurnId={view.activeTurnId}
          activeTurnStatus={view.activeTurnStatus}
          dispatchedTurnId={view.dispatchedTurnId}
          lastTurnStatus={view.lastTurnStatus}
          onStop={dispatch.stopTurn}
          onConfigureModel={openWorkbench ?? (() => undefined)}
          onRunAction={(action, text) => runAction(selectedItem, action, text)}
          revision={selectedStamp}
        />
      ) : null}
    </div>
  )
}

function turnStatusText(status: MessageDto['status']): string {
  if (status === 'pending') return '服务端已收件 · 排队中'
  if (status === 'processing') return '主脑处理中'
  if (status === 'done') return '已完成'
  if (status === 'aborted') return '已停止'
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
      ? activeTurnStatus === 'processing' ? '主脑处理中' : '服务端已收件 · 排队中'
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

function ConversationStream({ messages, items }: { readonly messages: readonly MessageDto[]; readonly items: readonly WorkItemDto[] }) {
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
  return (
    <div className="stream" data-mission-messages>
      {turns.map((turn) => {
        const user = turn.find((message) => message.role === 'user')
        const replies = turn.filter((message) => message.role === 'assistant')
        const ref = user ? taskRefOf(user) : null
        const target = ref ? items.find((item) => item.id === ref) : undefined
        return (
          <div key={turn[0].id} className="turn">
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
    </div>
  )
}
