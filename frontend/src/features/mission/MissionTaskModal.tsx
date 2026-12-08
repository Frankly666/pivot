/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionTaskModal.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:949 (data-act="cmd-task")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { Suspense, useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { CardAction, GateDto, MessageReceiptDto, MessageSubmissionDto, SettingsDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import type { ConsoleDispatch } from '../../registry/types'
import { ACCESS_LABELS, gateLabel, STATE_LABELS } from '../../lib/labels'
import { Markdown } from '../../lib/markdown'
import { resolveArtifactRenderer } from '../../registry/renderers'
import { Button, CloseGlyph } from '../../ui/primitives'
import { CardActionBar } from '../../ui/CardActionBar'
import { actionContext, cardActions } from './cardActions'
import { MissionComposer } from './MissionComposer'
import { TaskTimeline, processActivity } from './TaskTimeline'
import { useTaskEvents } from './useTaskEvents'
import { useStickToBottom } from './useStickToBottom'
import { BackToBottomButton, RunningStrip, TimelineSkeleton } from './DialogueMotionParts'
import { AnimatePresence, dialogueMotion, dialogueTransition, motion, useReduceMotion } from './boardMotion'

function stateTone(state: WorkItemDto['state']): string {
  if (state === 'working' || state === 'queued') return 'running'
  if (state === 'waiting') return 'attention'
  if (state === 'failed' || state === 'cancelled') return 'archived'
  return 'done'
}

/** 任务要求 / 最新结果 / 产物 / 进度 / 底部元信息。 */
function TaskDetailBody({ item, gate, transport, revision, contentRef, onActivity }: {
  readonly item: WorkItemDto
  readonly gate?: GateDto
  readonly transport: KernelTransport
  readonly revision: string
  readonly contentRef: (node: HTMLElement | null) => void
  readonly onActivity: (activity: { readonly summary: string; readonly actor: string } | null) => void
}) {
  const { events, status } = useTaskEvents(transport, item.id, revision)
  useEffect(() => {
    const activity = status === 'ready' ? processActivity(events) : null
    onActivity(activity ? { summary: activity.summary, actor: activity.actor } : null)
  }, [events, status, onActivity])
  const result = item.blocker || item.latest_result || item.next_action || '进行中'
  const resultLabel = item.blocker ? '受阻原因' : item.latest_result ? '最新结果' : item.next_action ? '下一步' : '任务状态'
  const updated = new Date(item.updated_at).toLocaleString('zh-CN', { hour12: false })
  return (
    <div className="mission-modal-body__page" ref={contentRef}>
      <div className="mission-task-meta">
        <span className={`mission-action-badge is-${stateTone(item.state)}`}><span className="mission-action-badge__dot" aria-hidden="true" />{gateLabel(gate?.kind) ?? STATE_LABELS[item.state]}</span>
        <time className="mission-task-meta__time" dateTime={item.updated_at}>{updated}</time>
      </div>

      <section className="focus-prompt-card" aria-labelledby="mission-task-goal-label">
        <h3 id="mission-task-goal-label" className="focus-prompt-card__label">任务要求</h3>
        <p className="focus-prompt-card__body">{item.goal}</p>
      </section>

      <section className="focus-turn" aria-labelledby="mission-task-result-label">
        <h3 id="mission-task-result-label" className="focus-prompt-card__label">{resultLabel}</h3>
        <Markdown className="focus-turn__prose" text={result} />
      </section>

      {item.artifacts.length > 0 ? (
        <section className="mission-task-evidence" aria-labelledby="mission-task-artifacts-label">
          <h3 id="mission-task-artifacts-label" className="focus-prompt-card__label">任务产物</h3>
          <div className="mission-card__evidence">
            {item.artifacts.map((artifact) => {
              const Renderer = resolveArtifactRenderer(artifact.kind)
              return (
                <Suspense key={artifact.sha256} fallback={<span className="chip">{artifact.title || artifact.kind}</span>}>
                  <Renderer artifact={artifact} href={transport.resolveHref(artifact.uri)} transport={transport} />
                </Suspense>
              )
            })}
          </div>
        </section>
      ) : null}

      <section className="mission-task-steps" aria-labelledby="mission-task-steps-label">
        <h3 id="mission-task-steps-label" className="focus-prompt-card__label">执行进度</h3>
        {status === 'loading' ? <TimelineSkeleton /> : null}
        {status === 'failed' ? <p className="timeline__empty is-error" role="alert">执行步骤读取失败，请稍后重试。</p> : null}
        {status === 'ready' ? <TaskTimeline events={events} /> : null}
      </section>

      <dl className="mission-task-facts">
        <div><dt>任务编号</dt><dd>{item.id}</dd></div>
        <div><dt>权限</dt><dd>{ACCESS_LABELS[item.access]}</dd></div>
        <div><dt>优先级</dt><dd>P{item.priority}</dd></div>
        <div><dt>插件</dt><dd>{item.plugin}</dd></div>
      </dl>
    </div>
  )
}

export function MissionTaskModal({
  item,
  gate,
  connected,
  onClose,
  onContinue,
  transport,
  tasks,
  preferences,
  settings,
  dispatch,
  activeTurnId,
  activeTurnStatus,
  dispatchedTurnId,
  lastTurnStatus = null,
  onConfigureModel,
  onRunAction,
  revision = '',
}: {
  readonly item: WorkItemDto
  readonly gate?: GateDto
  readonly connected: boolean
  readonly onClose: () => void
  readonly onContinue: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  readonly transport: KernelTransport
  readonly tasks: readonly WorkItemDto[]
  readonly preferences: Readonly<Record<string, string>>
  readonly settings?: SettingsDto | null
  readonly dispatch?: ConsoleDispatch
  readonly activeTurnId: string | null
  readonly activeTurnStatus: 'pending' | 'processing' | null
  readonly dispatchedTurnId: string | null
  readonly lastTurnStatus?: { turnId: string; status: MessageReceiptDto['status'] } | null
  readonly onConfigureModel: () => void
  readonly onRunAction?: (action: CardAction, text?: string) => void
  /** Stamp of the open task row; it changes on every SSE task push for this task, so the timeline refreshes in place. */
  readonly revision?: string
}) {
  const closeRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  const reduce = useReduceMotion()
  const { scrollRef, contentRef, showButton, scrollToBottom } = useStickToBottom()
  // M4: the current step is reported up from the timeline's event data; the strip is pinned
  // above the compact composer and never enters the message flow.
  const [activity, setActivity] = useState<{ readonly summary: string; readonly actor: string } | null>(null)
  const onActivity = useCallback((next: { readonly summary: string; readonly actor: string } | null) => setActivity(next), [])
  const running = !!(activeTurnId || activeTurnStatus)
  const canContinue = connected && (item.state === 'done' || item.state === 'waiting')
  const actions = gate ? cardActions(item, [gate]).filter((action) => action.kind === 'command') : []
  const gateText = gateLabel(gate?.kind)
  const identity = item.repo || 'Pivot'
  const handleComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onClose()
    }
  }

  useEffect(() => {
    closeRef.current?.focus()
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (event.defaultPrevented || event.target instanceof Element && event.target.closest('[role="menu"], .mission-composer__preview')) return
        event.preventDefault()
        onClose()
        return
      }
      if (event.key !== 'Tab') return
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>('button:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]')
      if (!focusable?.length) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [onClose])

  return (
    <div className="pivot-modal-backdrop mission-modal-backdrop" data-mission-task-modal="open" onClick={onClose}>
      <div ref={dialogRef} className="mission-modal-dialog" role="dialog" aria-modal="true" aria-labelledby="mission-task-modal-title" onClick={(event) => event.stopPropagation()}>
        <header className="mission-modal-bar">
          <div className="mission-modal-bar__title-wrap">
            <h2 id="mission-task-modal-title" title={item.goal}>{item.goal}</h2>
            <span className="mission-modal-bar__meta">{identity}{item.iteration > 1 ? ` · 第 ${item.iteration} 轮` : ''}</span>
          </div>
          <button ref={closeRef} type="button" className="mission-modal-bar__btn" aria-label="关闭" title="关闭弹窗 (Esc)" onClick={onClose}>
            <CloseGlyph />
          </button>
        </header>

        <div className="mission-modal-body" ref={scrollRef}>
          <TaskDetailBody item={item} gate={gate} transport={transport} revision={revision} contentRef={contentRef} onActivity={onActivity} />
          <AnimatePresence initial={false}>
            {showButton ? (
              <motion.div key="back-to-bottom" className="mission-modal-bottom-anchor" initial={reduce ? false : dialogueMotion.bottomButton.initial} animate={dialogueMotion.bottomButton.animate} exit={dialogueMotion.bottomButton.exit} transition={dialogueTransition('bottomButton', reduce)}>
                <BackToBottomButton onClick={scrollToBottom} />
              </motion.div>
            ) : null}
          </AnimatePresence>

          {gate && actions.length > 0 && onRunAction ? (
            <div className="mission-modal-decision">
              <section className="decision" aria-label="需要你决定">
                <div className="decision__head">
                  <span className="dot" data-state="attention" aria-hidden="true" />
                  {gateText}
                </div>
                <CardActionBar actions={actions} context={actionContext(item, [gate], actions[0])} disabled={!connected} hint={gateText} onRun={onRunAction} resolveHref={(href) => transport.resolveHref(href)} />
              </section>
            </div>
          ) : null}
        </div>

        <RunningStrip activity={activity} reduce={reduce} running={running} />

        {canContinue ? (
          <div className="mission-modal-composer">
            <MissionComposer connected={connected} activeTurnId={activeTurnId} activeTurnStatus={activeTurnStatus} dispatchedTurnId={dispatchedTurnId} lastTurnStatus={lastTurnStatus} seedText="" tasks={tasks} preferences={preferences} settings={settings} dispatch={dispatch} transport={transport} onUpload={(file, name, signal) => transport.uploadAttachment(file, name, signal)} initialTarget={item} onSend={onContinue} onConfigureModel={onConfigureModel} onTextareaKeyDown={handleComposerKeyDown} compact />
          </div>
        ) : (
          <footer className="mission-modal-foot">
            <span className="mission-modal-foot__state">{item.next_action || STATE_LABELS[item.state]}</span>
            <Button onClick={onClose}>关闭</Button>
          </footer>
        )}
      </div>
    </div>
  )
}
