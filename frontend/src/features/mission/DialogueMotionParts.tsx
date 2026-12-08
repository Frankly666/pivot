/** M3–M5 · small presence parts shared by the composer and the task detail.
 * Rhythm comes from boardMotion (120/180/240ms + the Pivot easing); no spring, no overshoot.
 */
import { ArrowDown, ListOrdered, LoaderCircle, SendHorizonal } from 'lucide-react'
import { SendGlyph } from '../../ui/primitives'
import { AnimatePresence, dialogueMotion, dialogueTransition, motion, useReduceMotion } from './boardMotion'

export type SendSlotState = 'send' | 'sending' | 'queued'

/** Which icon the single round slot shows. Running turns still allow queued sends. */
export function sendSlotState(args: {
  readonly sending: boolean
  readonly hasDraft: boolean
  readonly activeTurnId: string | null
  readonly activeTurnStatus?: 'pending' | 'processing' | null
}): SendSlotState {
  if (args.sending) return 'sending'
  if (args.hasDraft && (args.activeTurnId || args.activeTurnStatus === 'pending')) return 'queued'
  return 'send'
}

/** M3 · one circle, one slot: icons cross-fade in place (fast 120ms, scale 0.9→1). */
export function SendSlotIcon({ state }: { readonly state: SendSlotState }) {
  const reduce = useReduceMotion()
  // The slot container stays mounted; only the icon key changes so the outgoing and incoming
  // glyphs overlap in the same circle for a true cross-fade.
  return (
    <span className="mission-composer__send-slot" data-send-slot={state} aria-hidden="true">
      <AnimatePresence initial={false}>
        <motion.span
          key={state}
          className="mission-composer__send-slot-icon"
          initial={reduce ? false : dialogueMotion.slotIcon.initial}
          animate={dialogueMotion.slotIcon.animate}
          exit={dialogueMotion.slotIcon.exit}
          transition={dialogueTransition('slotIcon', reduce)}
        >
          {state === 'send' ? <SendGlyph /> : state === 'sending' ? <LoaderCircle size={15} aria-hidden="true" /> : <SendHorizonal size={15} aria-hidden="true" />}
        </motion.span>
      </AnimatePresence>
    </span>
  )
}

/** M5 · first-load event skeleton: alternating bubbles, shimmer 1.6s, Pivot tokens only. */
export function TimelineSkeleton() {
  return (
    <div className="timeline-skeleton" data-task-timeline="loading" role="status" aria-label="正在读取执行步骤">
      {[0, 1, 2, 3].map((row) => (
        <div className={`timeline-skeleton__row is-${row % 2 === 0 ? 'left' : 'right'}`} key={row} aria-hidden="true">
          <span className="timeline-skeleton__kind" />
          <span className="timeline-skeleton__bubble"><i /><i /></span>
        </div>
      ))}
    </div>
  )
}

/** M1 · 40px round "back to bottom" button; presence lives in the caller's AnimatePresence. */
export function BackToBottomButton({ onClick }: { readonly onClick: () => void }) {
  return (
    <button type="button" className="timeline-back-to-bottom" aria-label="回到底部" title="回到底部" onClick={onClick}>
      <ArrowDown size={16} aria-hidden="true" />
    </button>
  )
}

/** M4 · running strip pinned above the compact composer, never a message row. */
export function RunningStrip({ activity, reduce, running }: {
  readonly activity: { readonly summary: string; readonly actor: string } | null
  readonly reduce: boolean
  readonly running: boolean
}) {
  const text = activity?.summary ?? '当前回合执行中'
  const worker = activity?.actor.startsWith('wrk_') ? activity.actor : null
  return (
    <AnimatePresence initial={false}>
      {running ? (
        <motion.div
          key="running-strip"
          className="mission-running-strip"
          data-task-running-strip="true"
          initial={reduce ? false : dialogueMotion.strip.initial}
          animate={dialogueMotion.strip.animate}
          exit={dialogueMotion.strip.exit}
          transition={dialogueTransition('strip', reduce)}
        >
          <div className="mission-running-strip__inner">
            <span className="mission-running-strip__live"><i aria-hidden="true" /></span>
            <span className="mission-running-strip__label">正在做</span>
            <span className="mission-running-strip__text" title={text}>{text}</span>
            {worker ? <span className="mission-running-strip__worker"><ListOrdered size={12} aria-hidden="true" />{worker}</span> : null}
          </div>
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}
