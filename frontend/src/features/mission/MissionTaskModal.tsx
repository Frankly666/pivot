import { Suspense, useEffect, useRef, type KeyboardEvent } from 'react'
import type { CardAction, GateDto, MessageReceiptDto, MessageSubmissionDto, SettingsDto, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { resolveArtifactRenderer } from '../../registry/renderers'
import { Button, CloseGlyph } from '../../ui/primitives'
import { CardActionBar } from '../../ui/CardActionBar'
import { actionContext, cardActions } from './cardActions'
import { MissionComposer } from './MissionComposer'

const STATE_LABELS: Record<WorkItemDto['state'], string> = {
  queued: '排队中',
  working: '进行中',
  waiting: '待拍板',
  done: '已完成',
  failed: '受阻',
  cancelled: '已取消',
}

function stateTone(state: WorkItemDto['state']): string {
  if (state === 'working' || state === 'queued') return 'running'
  if (state === 'waiting') return 'attention'
  if (state === 'failed' || state === 'cancelled') return 'archived'
  if (state === 'done') return 'done'
  return 'active'
}

export function MissionTaskModal({
  item,
  gate,
  connected,
  onClose,
  onContinue,
  transport,
  tasks,
  settings,
  activeTurnId,
  activeTurnStatus,
  dispatchedTurnId,
  lastTurnStatus = null,
  onStop,
  onConfigureModel,
  onRunAction,
}: {
  readonly item: WorkItemDto
  readonly gate?: GateDto
  readonly connected: boolean
  readonly onClose: () => void
  readonly onContinue: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  readonly transport: KernelTransport
  readonly tasks: readonly WorkItemDto[]
  readonly settings: SettingsDto | null
  readonly activeTurnId: string | null
  readonly activeTurnStatus: 'pending' | 'processing' | null
  readonly dispatchedTurnId: string | null
  readonly lastTurnStatus?: { turnId: string; status: MessageReceiptDto['status'] } | null
  readonly onStop: (turnId: string) => Promise<{ turn_id: string; status: MessageReceiptDto['status']; aborted: boolean }>
  readonly onConfigureModel: () => void
  readonly onRunAction?: (action: CardAction, text?: string) => void
}) {
  const closeRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  const result = item.blocker || item.latest_result || item.next_action || '进行中'
  const resultLabel = item.blocker ? '受阻原因' : item.latest_result ? '最新结果' : item.next_action ? '下一步' : '任务状态'
  const canContinue = connected && (item.state === 'done' || item.state === 'waiting')
  const actions = gate ? cardActions(item, [gate]).filter((action) => action.kind === 'command') : []
  const gateLabel = gate?.kind === 'review' ? '待验收' : gate?.kind === 'approval' ? '待批准' : '等你回答'
  const updated = new Date(item.updated_at).toLocaleString('zh-CN', { hour12: false })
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

        <div className="mission-modal-body">
          <div className="mission-modal-body__page">
            <div className="mission-task-meta">
              <span className={`mission-action-badge is-${stateTone(item.state)}`}><span className="mission-action-badge__dot" aria-hidden="true" />{STATE_LABELS[item.state]}</span>
              <span className="mission-task-meta__plugin">{item.plugin}</span>
              <time className="mission-task-meta__time" dateTime={item.updated_at}>{updated}</time>
            </div>

            <section className="focus-prompt-card" aria-labelledby="mission-task-goal-label">
              <h3 id="mission-task-goal-label" className="focus-prompt-card__label">任务要求</h3>
              <p className="focus-prompt-card__body">{item.goal}</p>
            </section>

            <section className="focus-turn" aria-labelledby="mission-task-result-label">
              <h3 id="mission-task-result-label" className="focus-prompt-card__label">{resultLabel}</h3>
              <p className="focus-turn__prose">{result}</p>
            </section>

            {gate && actions.length > 0 && onRunAction ? (
              <section className="decision" aria-label="需要你决定">
                <div className="decision__head">
                  <span className="dot" data-state="attention" aria-hidden="true" />
                  {gateLabel}
                </div>
                <CardActionBar actions={actions} context={actionContext(item, [gate], actions[0])} disabled={!connected} hint={gateLabel} onRun={onRunAction} resolveHref={(href) => transport.resolveHref(href)} />
              </section>
            ) : null}

            {item.artifacts.length > 0 ? (
              <section className="mission-task-evidence" aria-labelledby="mission-task-artifacts-label">
                <h3 id="mission-task-artifacts-label" className="focus-prompt-card__label">任务产物</h3>
                <div className="mission-card__evidence">
                  {item.artifacts.map((artifact) => {
                    const Renderer = resolveArtifactRenderer(artifact.kind)
                    return (
                      <Suspense key={artifact.sha256} fallback={<span className="chip">{artifact.title || artifact.kind}</span>}>
                        <Renderer artifact={artifact} href={transport.resolveHref(artifact.uri)} />
                      </Suspense>
                    )
                  })}
                </div>
              </section>
            ) : null}

            <dl className="mission-task-facts">
              <div><dt>任务编号</dt><dd>{item.id}</dd></div>
              <div><dt>权限</dt><dd>{item.access}</dd></div>
              <div><dt>优先级</dt><dd>P{item.priority}</dd></div>
            </dl>
          </div>
        </div>

        {canContinue ? (
          <div className="mission-modal-composer">
            <MissionComposer connected={connected} activeTurnId={activeTurnId} activeTurnStatus={activeTurnStatus} dispatchedTurnId={dispatchedTurnId} lastTurnStatus={lastTurnStatus} seedText="" tasks={tasks} settings={settings} transport={transport} onUpload={(file, name, signal) => transport.uploadAttachment(file, name, signal)} initialTarget={item} onSend={onContinue} onStop={onStop} onConfigureModel={onConfigureModel} onTextareaKeyDown={handleComposerKeyDown} compact />
          </div>
        ) : (
          <footer className="mission-modal-foot">
            <span className="mission-task-meta__plugin">{item.next_action || STATE_LABELS[item.state]}</span>
            <Button onClick={onClose}>关闭</Button>
          </footer>
        )}
      </div>
    </div>
  )
}
