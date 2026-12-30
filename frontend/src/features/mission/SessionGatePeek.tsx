/* SA-62 W0 second rework · W-A03 — session clarify surface.
 *
 * The kernel's open clarify gates have `task_id: null`. 待你处理 has ONE card
 * per gate (sessionGates.ts); clicking one opens this peek for THAT gate, which
 * reuses the SAME donor `.mission-peek` shell, the peek pill classes and
 * `CardSheet`: no new CSS / no new aesthetic.
 * Resolve is ONLY `CardSheet` → onRunAction → cardActionRunner →
 * `KernelTransport.resolveGate` (stage binds this gate's real id as context).
 * There is deliberately no composer, no task-detail GET, no artifact or walker
 * path — this is a session gate, not a task.
 */
import { useRef, useState } from 'react'
import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { CloseGlyph } from '../../ui/primitives'
import { CardSheet } from './CardSheet'
import { BoardDock } from './BoardDock'
import { sessionCardActions } from './sessionGates'
import { useBodyFlag } from '../../ui/surfaceState'

export function SessionGatePeek({ item, gate, connected, compact, onClose, onRunAction }: {
  readonly item: WorkItemDto
  readonly gate: GateDto
  readonly connected: boolean
  readonly compact?: boolean
  readonly onClose: () => void
  readonly onRunAction: (action: CardAction, text?: string) => void
}) {
  useBodyFlag('peekOpen', true)
  const actions = sessionCardActions(item, [gate])
  const sheet = actions[0]
  const [folded, setFolded] = useState(false)
  const reopen = useRef<HTMLButtonElement>(null)
  const reply = useRef<HTMLDivElement>(null)
  const message = typeof gate.payload?.question === 'string' ? gate.payload.question : ''
  return (
    <BoardDock
      className="mission-peek"
      data-mission-peek="open"
      data-mission-session-gate-peek={gate.id}
      role="dialog"
      aria-modal={!!compact}
      onKeyDown={event => {
        if (compact) keepDialogFocus(event)
        if (event.key === 'Escape' && !event.nativeEvent.isComposing) onClose()
      }}
      aria-labelledby="mission-session-gate-title"
    >
      <header className="mission-modal-bar">
        <div className="mission-modal-bar__title-wrap">
          <h2 id="mission-session-gate-title" title={message}>会话澄清</h2>
        </div>
        <button type="button" autoFocus={compact} className="mission-modal-bar__btn" aria-label="关闭" title="关闭弹窗 (Esc)" onClick={onClose}>
          <CloseGlyph />
        </button>
      </header>
      <div className="mission-modal-body">
        <div className="mission-modal-body__page mission-peek__page" data-peek-detail>
          <h1 className="mission-peek__title" data-kernel-pill="goal">{message || item.goal}</h1>
          <div className="mission-peek__pills" data-peek-pills>
            <span className="mission-peek__pill mission-action-badge is-attention" data-kernel-pill="state"><span className="mission-action-badge__dot" aria-hidden="true" />等你回答</span>
            <span className="mission-peek__pill" data-kernel-pill="gate-id">{gate.id}</span>
          </div>
          {message ? <section className="mission-peek__description" aria-label="门禁问题"><p className="focus-prompt-card__body">{message}</p></section> : null}
          <dl className="mission-task-facts mission-peek__facts">
            <div><dt>门禁类型</dt><dd>clarify</dd></div>
            <div><dt>所属任务</dt><dd>会话级</dd></div>
          </dl>
        </div>
      </div>
      {sheet ? (
        <div ref={reply} hidden={folded} className="mission-peek__sheet" data-peek-card-sheet data-kernel-gate-sheet data-kernel-gate-id={gate.id}>
          <CardSheet
            key={sheet.id}
            item={item}
            gate={gate}
            actions={actions}
            initial={sheet}
            connected={connected}
            onRun={(action, text) => { onClose(); onRunAction(action, text) }}
            onClose={() => {
              setFolded(true)
              requestAnimationFrame(() => reopen.current?.focus({ preventScroll: true }))
            }}
          />
        </div>
      ) : null}
      {/* Folding is not cancellation: keep CardSheet mounted and retain its draft until this gate closes. */}
      {sheet && folded && <button ref={reopen} className="mobile-gate-reopen" type="button" onClick={() => {
        setFolded(false)
        requestAnimationFrame(() => reply.current?.querySelector('input')?.focus())
      }}>回答问题</button>}
    </BoardDock>
  )
}
