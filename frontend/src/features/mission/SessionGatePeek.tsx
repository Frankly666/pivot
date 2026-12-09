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
import { useState } from 'react'
import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { CloseGlyph } from '../../ui/primitives'
import { CardSheet } from './CardSheet'
import { motion, peekPanelMotion, useReduceMotion } from './boardMotion'
import { sessionCardActions } from './sessionGates'

export function SessionGatePeek({ item, gate, connected, onClose, onRunAction }: {
  readonly item: WorkItemDto
  readonly gate: GateDto
  readonly connected: boolean
  readonly onClose: () => void
  readonly onRunAction: (action: CardAction, text?: string) => void
}) {
  const reduce = useReduceMotion()
  const pm = peekPanelMotion(reduce)
  const actions = sessionCardActions(item, [gate])
  const [sheet, setSheet] = useState<CardAction | null>(actions[0] ?? null)
  const message = typeof gate.payload?.question === 'string' ? gate.payload.question : ''
  return (
    <motion.aside
      className="mission-peek"
      data-mission-peek="open"
      data-mission-session-gate-peek={gate.id}
      role="dialog"
      aria-modal="false"
      aria-labelledby="mission-session-gate-title"
      initial={pm.initial}
      animate={pm.animate}
      exit={pm.exit}
    >
      <header className="mission-modal-bar">
        <div className="mission-modal-bar__title-wrap">
          <h2 id="mission-session-gate-title" title={message}>会话澄清</h2>
        </div>
        <button type="button" className="mission-modal-bar__btn" aria-label="关闭" title="关闭弹窗 (Esc)" onClick={onClose}>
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
        <div className="mission-peek__sheet" data-peek-card-sheet data-kernel-gate-sheet data-kernel-gate-id={gate.id}>
          <CardSheet
            key={sheet.id}
            item={item}
            gate={gate}
            actions={actions}
            initial={sheet}
            connected={connected}
            onRun={(action, text) => { setSheet(null); onClose(); onRunAction(action, text) }}
            onClose={() => setSheet(null)}
          />
        </div>
      ) : null}
    </motion.aside>
  )
}
