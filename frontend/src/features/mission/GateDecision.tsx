import { useEffect, useId, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react'
import { Dialog } from 'radix-ui'
import { AlertCircle, ArrowUpRight, LoaderCircle, X } from 'lucide-react'
import type { CardAction, CardActionRequest, GateDto, WorkItemDto } from '../../contracts/api'
import { kernelGateAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { Markdown } from '../../lib/markdown'
import { actionContext } from './cardActions'
import { isPlainEnterSubmit } from './keyboardIntent'
import {
  ACCESS_LABELS, actionConfirmCopy, decisionLabel, findGateModel,
  KIND_META, questionText, quickOptions, type GateDecisionModel,
} from './gateDecisionModel'
import { cleanMarkdownSnippet, displaySummary } from './summaryText'
import { triggerOptimisticShake } from '../../ui/waitingMotion'
import { useBodyFlag } from '../../ui/surfaceState'

export { findGateModel, type GateDecisionModel }
const stopEvent = (event: MouseEvent) => { event.stopPropagation() }

export interface GateDecisionCardProps {
  readonly item: WorkItemDto
  readonly model: GateDecisionModel
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly stateReady?: boolean
  readonly titleId?: string
  readonly descId?: string
  readonly variant: 'dialog' | 'overlay'
  readonly autoFocusInput?: boolean
  readonly onSubmit: (request: CardActionRequest) => Promise<void>
  readonly onClose?: () => void
  readonly onMinimize?: () => void
  readonly onOpenTask?: () => void
  readonly onResolved?: () => void
}

export function GateDecisionCard({
  item, model, gates, connected, stateReady = true, titleId, descId,
  variant, autoFocusInput = true, onSubmit, onClose, onMinimize, onOpenTask, onResolved,
}: GateDecisionCardProps) {
  const { gate, actions, isSession } = model
  const meta = KIND_META[gate.kind]
  const body = questionText(item, gate)
  const suggestions = quickOptions(gate, body)
  const directInputAction = actions.length === 1 && actions[0].input ? actions[0] : null
  const [activeId, setActiveId] = useState<string | null>(() => directInputAction?.id ?? null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const attempt = useRef<{ key: string; id: string } | null>(null)
  const cardRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const composing = useRef(false)

  useEffect(() => {
    setActiveId(directInputAction?.id ?? null); setText(''); setError(''); attempt.current = null
  }, [gate.id, directInputAction?.id])
  useEffect(() => {
    if (!autoFocusInput || !directInputAction) return
    const frame = requestAnimationFrame(() => inputRef.current?.focus({ preventScroll: true }))
    return () => cancelAnimationFrame(frame)
  }, [autoFocusInput, directInputAction?.id, gate.id])

  const activeAction = actions.find((action) => action.id === activeId) ?? null
  const confirmMessage = activeAction ? actionConfirmCopy(item, activeAction) : ''
  const canSubmit = connected && stateReady && !busy
  const requiresText = Boolean(activeAction?.input?.required && !text.trim())
  const disabledNote = !connected ? '当前未连接，恢复连接后可提交' : !stateReady ? '正在同步最新任务状态，请稍候…' : ''
  const optionalNote = gate.kind === 'approval' || gate.kind === 'review'
  const showTextarea = Boolean(activeAction?.input || optionalNote)
  const inputPlaceholder = activeAction?.input?.placeholder ?? (gate.kind === 'approval'
    ? '附带说明或补充指令（选填）…'
    : gate.kind === 'review'
      ? '验收意见或返工说明（选填）…'
      : '输入回复…')
  const shortcutHint = '↩'
  const confirmingStep = Boolean(activeAction && !directInputAction)
  const resetStep = () => { setActiveId(null); setText(''); setError('') }

  async function dispatchAction(action: CardAction, value?: string) {
    if (!canSubmit) return
    const trimmed = value?.trim() ?? ''
    if (action.input?.required && !trimmed) {
      setError('请先填写你的内容后再提交。')
      triggerOptimisticShake(cardRef.current)
      inputRef.current?.focus()
      return
    }
    setError('')
    const key = JSON.stringify([gate.id, action.id, trimmed])
    if (attempt.current?.key !== key) attempt.current = { key, id: uid('cmd') }
    const context = isSession
      ? { taskId: null, gateId: gate.id, decision: (kernelGateAction(action.id)?.decision as 'answer' | undefined) ?? 'answer' }
      : actionContext(item, gates, action)
    setBusy(true)
    try {
      await onSubmit({ action, context, commandId: attempt.current.id, text: trimmed || undefined })
      attempt.current = null
      onResolved?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '提交失败，请重试')
      triggerOptimisticShake(cardRef.current)
    } finally { setBusy(false) }
  }

  function handleActionClick(action: CardAction) {
    if (!canSubmit) return
    setError('')
    if (action !== activeAction && (action.input || actionConfirmCopy(item, action))) {
      setActiveId(action.id); requestAnimationFrame(() => inputRef.current?.focus({ preventScroll: true })); return
    }
    void dispatchAction(action, action.input || optionalNote ? text : undefined)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Escape' && !event.nativeEvent.isComposing && !composing.current) {
      if (!directInputAction && activeAction) { event.preventDefault(); event.stopPropagation(); resetStep() }
      return
    }
    if (!isPlainEnterSubmit({
      key: event.key,
      shiftKey: event.shiftKey,
      repeat: event.repeat,
      isComposing: event.nativeEvent.isComposing,
      composing: composing.current,
      keyCode: event.keyCode || event.nativeEvent.keyCode,
    })) return
    if (!activeAction || !canSubmit || requiresText) return
    event.preventDefault()
    void dispatchAction(activeAction, text)
  }

  const secondaryFirst = [...actions].sort((a, b) => (a.tone === 'primary' ? 1 : 0) - (b.tone === 'primary' ? 1 : 0))
  const displayedActions = activeAction && !directInputAction ? [activeAction] : secondaryFirst

  return (
    <div ref={cardRef} className={`gate-card gate-card--${variant}`} data-gate-card="" data-gate-kind={gate.kind} onClick={stopEvent}>
      <span className="gate-card__grabber" aria-hidden="true" />
      <header className="gate-card__head">
        <div className="gate-card__eyebrow">
          <span className="gate-card__dot" aria-hidden="true" />
          <h3 id={titleId} className="gate-card__title">{meta.heading}</h3>
          {!isSession && item.access !== 'readonly' && (
            <span className={`gate-card__meta${item.access === 'external' && gate.kind === 'approval' ? ' is-warn' : ''}`}>
              · {ACCESS_LABELS[item.access]}
            </span>
          )}
          {isSession && <span className="gate-card__meta">· 会话确认</span>}
        </div>
        {variant === 'overlay' && onMinimize && (
          <button type="button" className="gate-card__peek" data-gate-peek-chat="" onClick={onMinimize}>先看对话</button>
        )}
        {variant === 'dialog' && onClose && (
          <button type="button" className="gate-card__close" aria-label="关闭" onClick={onClose}>
            <X size={15} strokeWidth={1.75} aria-hidden="true" />
          </button>
        )}
      </header>

      <div className="gate-card__body">
        {!isSession && (
          <p className="gate-card__goal" title={item.goal}>{item.goal}</p>
        )}
        <div id={descId} className="gate-card__question">
          <Markdown text={cleanMarkdownSnippet(displaySummary(body))} className="gate-card__md" />
        </div>
        {activeAction && confirmMessage && !directInputAction && (
          <p className="gate-card__confirm" data-tone={activeAction.tone} role="alert">
            <AlertCircle size={13} strokeWidth={1.8} aria-hidden="true" /><span>{confirmMessage}</span>
          </p>
        )}
        {showTextarea && (
          <textarea ref={inputRef} className="gate-card__input" rows={gate.kind === 'clarify' ? 3 : 2}
            disabled={busy || !connected || !stateReady} aria-label={inputPlaceholder}
            aria-keyshortcuts="Enter" title="Enter 提交 · Shift+Enter 换行"
            placeholder={inputPlaceholder} value={text}
            onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }}
            onChange={(event) => { setText(event.target.value); setError('') }} onKeyDown={handleKeyDown} />
        )}
        {suggestions.length > 0 && showTextarea && (
          <div className="gate-card__suggestions" role="group" aria-label="快捷填入">
            {suggestions.map((option) => (
              <button key={option} type="button" className={`gate-card__suggestion${text.trim() === option ? ' is-active' : ''}`}
                disabled={!canSubmit} onClick={() => { setText(option); setError(''); inputRef.current?.focus({ preventScroll: true }) }}>
                {option}
              </button>
            ))}
          </div>
        )}
        {disabledNote && <p className="gate-card__notice" role="status"><AlertCircle size={13} aria-hidden="true" /><span>{disabledNote}</span></p>}
        {error && <p className="gate-card__notice is-error" role="alert"><AlertCircle size={13} aria-hidden="true" /><span>{error}</span></p>}
      </div>

      <footer className="gate-card__foot">
        <div className="gate-card__foot-meta">
          {variant === 'dialog' && onOpenTask && !isSession && !confirmingStep && (
            <button type="button" className="gate-card__link-btn" onClick={onOpenTask}>
              <span>查看任务</span><ArrowUpRight size={12} strokeWidth={1.8} aria-hidden="true" />
            </button>
          )}
          {variant === 'dialog' && confirmingStep && (
            <button type="button" className="gate-card__link-btn" disabled={busy} onClick={resetStep}>返回</button>
          )}
        </div>
        <div className="gate-card__actions">
          {confirmingStep && variant === 'overlay' && (
            <button type="button" className="gate-card__btn" disabled={busy} onClick={resetStep}>返回</button>
          )}
          {variant === 'dialog' && directInputAction && onClose && (
            <button type="button" className="gate-card__btn is-quiet" disabled={busy} onClick={onClose}>稍后</button>
          )}
          {displayedActions.map((action) => {
            const confirming = activeAction?.id === action.id && !directInputAction
            const disabled = !canSubmit || (confirming && !!action.input?.required && !text.trim()) || (directInputAction?.id === action.id && requiresText)
            const showKbd = !busy && action.tone === 'primary' && Boolean(activeAction) && !disabled
            const cls = `gate-card__btn${action.tone === 'primary' ? ' is-primary' : action.tone === 'danger' ? ' is-danger' : ''}${confirming && action.tone === 'danger' ? ' is-danger-solid' : ''}`
            return (
              <button key={action.id} type="button" className={cls} disabled={disabled}
                aria-busy={busy || undefined} data-gate-action={action.id} onClick={() => handleActionClick(action)}>
                {busy && (!activeAction || activeAction.id === action.id) && <LoaderCircle size={14} className="gate-card__spinner" aria-hidden="true" />}
                <span>{confirming ? `确认${action.label}` : decisionLabel(action, gate)}</span>
                {showKbd && <kbd className="gate-card__kbd" aria-hidden="true">{shortcutHint}</kbd>}
              </button>
            )
          })}
        </div>
      </footer>
    </div>
  )
}

/** Compact floating modal launched from a board card's 答复 / 查看请求 / 去验收 button. */
export function GateDecisionDialog({ item, model, gates, connected, onSubmit, onClose, onOpenTask }: {
  readonly item: WorkItemDto; readonly model: GateDecisionModel; readonly gates: readonly GateDto[]
  readonly connected: boolean; readonly onSubmit: (request: CardActionRequest) => Promise<void>
  readonly onClose: () => void; readonly onOpenTask?: () => void
}) {
  useBodyFlag('gateOpen', true)
  const titleId = useId(), descId = useId()
  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) onClose() }}>
      <Dialog.Portal>
        <Dialog.Overlay className="gate-scrim" onClick={stopEvent} />
        <Dialog.Content className="gate-dialog" aria-labelledby={titleId} aria-describedby={descId}
          onClick={stopEvent} onOpenAutoFocus={(event) => event.preventDefault()}>
          <GateDecisionCard item={item} model={model} gates={gates} connected={connected}
            titleId={titleId} descId={descId} variant="dialog" onSubmit={onSubmit}
            onClose={onClose} onOpenTask={onOpenTask} onResolved={onClose} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

/** Frosted scrim + centered decision card layered over a blocked task conversation. */
export function GateDecisionOverlay({ item, model, gates, connected, stateReady, minimized, onMinimize, onRestore, onSubmit }: {
  readonly item: WorkItemDto; readonly model: GateDecisionModel; readonly gates: readonly GateDto[]
  readonly connected: boolean; readonly stateReady: boolean; readonly minimized: boolean
  readonly onMinimize: () => void; readonly onRestore: () => void
  readonly onSubmit: (request: CardActionRequest) => Promise<void>
}) {
  const titleId = useId(), descId = useId()
  const meta = KIND_META[model.gate.kind]
  if (minimized) {
    return (
      <div className="gate-paused-bar" role="status" data-gate-paused-bar="" data-gate-kind={model.gate.kind}>
        <span className="gate-paused-bar__dot" aria-hidden="true" />
        <span className="gate-paused-bar__text">{meta.pausedText}</span>
        <button type="button" className="gate-paused-bar__cta" onClick={onRestore}>去处理</button>
      </div>
    )
  }
  return (
    <div
      className="gate-overlay"
      data-gate-overlay=""
      data-gate-kind={model.gate.kind}
      onKeyDown={(event) => {
        if (event.key !== 'Escape' || event.defaultPrevented || event.nativeEvent.isComposing) return
        event.preventDefault()
        event.stopPropagation()
        onMinimize()
      }}
    >
      <div
        className="gate-overlay__scrim"
        aria-hidden="true"
        onClick={(event) => {
          event.stopPropagation()
          onMinimize()
        }}
      />
      <div className="gate-overlay__dialog" role="dialog" aria-modal="false" aria-labelledby={titleId} aria-describedby={descId}>
        <GateDecisionCard item={item} model={model} gates={gates} connected={connected} stateReady={stateReady}
          titleId={titleId} descId={descId} variant="overlay" autoFocusInput={false}
          onSubmit={onSubmit} onMinimize={onMinimize} />
      </div>
    </div>
  )
}
