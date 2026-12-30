/* Shared motion rhythm for the mission board.
 * --dur-fast: 120ms, --dur-med: 180ms, --dur-slow: 240ms; --ease-out: cubic-bezier(0.2, 0.8, 0.2, 1).
 * Motion runs JS transforms, so it cannot read CSS vars; mirror them as seconds here and nowhere else.
 */
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useSyncExternalStore, type ReactNode, type RefObject } from 'react'
import { getMotionPreference, subscribeAppearance } from '../../lib/appearance'
import { AnimatePresence, animate, motion, useMotionValue, type AnimationPlaybackControls, type Transition } from 'motion/react'

/** Seconds mirror of tokens.css --dur-*; keep the two tables in sync. */
export const MOTION_DUR = { fast: 0.12, med: 0.18, slow: 0.24 } as const
/** Same curve as tokens.css --ease-out — calm deceleration, no overshoot/bounce. */
export const MOTION_EASE = [0.2, 0.8, 0.2, 1] as const

/* SA-33 · board/peek motion constants copied verbatim from the vendored side-peek source
 * (packages/ui/lib/motion.ts + drag-drop-animation.ts). Board cards, columns and the side
 * peek use ONLY these; dialogue/sheet motion above keeps the Pivot --dur-* rhythm. */
export const UI_EASE_OUT = [0.23, 1, 0.32, 1] as const
export const UI_EASE_IN = [0.4, 0, 1, 1] as const
export const UI_EASE_OUT_CSS = 'cubic-bezier(0.23, 1, 0.32, 1)'
export const UI_EASE_IN_CSS = 'cubic-bezier(0.4, 0, 1, 1)'
export const UI_MOTION_DURATION = { micro: 0.1, fast: 0.15, standard: 0.2 } as const
/** Drop settle of a lifted drag overlay (ISSUE_DROP_DURATION_MS = 170). */
export const DROP_SETTLE_DURATION = 0.17
/** Floating side peek width (`[--issue-peek-width:520px]`). */
export const PEEK_WIDTH = 520
export const PEEK_INSET = 8

/** Column drag: follow the pointer with no tween; on drop the order commit is a 240ms
 * layout FLIP for the source AND its sibling columns (no x→0 + DOM swap double offset). */
export const columnLayoutTransition = {
  x: { duration: 0 },
  y: { duration: 0 },
  scale: { duration: 0.16, ease: UI_EASE_OUT },
  layout: { duration: DROP_SETTLE_DURATION, ease: UI_EASE_OUT },
} as const satisfies Transition

/** Smooth decelerating glide for non-dragged sibling columns making room during a drag. */
export const columnSiblingTransition = {
  x: { duration: 0.22, ease: UI_EASE_OUT },
  y: { duration: 0.22, ease: UI_EASE_OUT },
  scale: { duration: 0.16, ease: UI_EASE_OUT },
  layout: { duration: DROP_SETTLE_DURATION, ease: UI_EASE_OUT },
} as const satisfies Transition

export interface ColumnSettleSnapshot {
  readonly centers: ReadonlyMap<string, number>
  readonly token: number
}

interface ColumnMotionControls {
  x?: AnimationPlaybackControls
  y?: AnimationPlaybackControls
  scale?: AnimationPlaybackControls
}

function stopMotionAxis(controls: ColumnMotionControls, axis: keyof ColumnMotionControls) {
  controls[axis]?.stop()
  controls[axis] = undefined
}

/** Drives live drag offset, sibling springs, and zero-replay drop settle from one MotionValue engine. */
export const BoardColumnMotion = memo(function BoardColumnMotion({
  id, className, dragActive, dragging, settling, shift, dragDistance = 0, dragDirection = 0, vertical, reduce,
  settleToken, settleRef, soloEmptyTodo, children,
}: {
  readonly id: string
  readonly className: string
  readonly dragActive: boolean
  readonly dragging: boolean
  readonly settling: boolean
  readonly shift: number
  readonly dragDistance?: number
  readonly dragDirection?: number
  readonly vertical: boolean
  readonly reduce: boolean
  readonly settleToken: number
  readonly settleRef: RefObject<ColumnSettleSnapshot | null>
  readonly soloEmptyTodo?: boolean
  readonly children: ReactNode
}) {
  const nodeRef = useRef<HTMLDivElement>(null)
  const x = useMotionValue(0)
  const y = useMotionValue(0)
  const scale = useMotionValue(1)
  const controlsRef = useRef<ColumnMotionControls>({})
  const handledTokenRef = useRef(0)
  const scaleTargetRef = useRef(1)

  useLayoutEffect(() => {
    const controls = controlsRef.current
    if (reduce) {
      stopMotionAxis(controls, 'x'); stopMotionAxis(controls, 'y'); stopMotionAxis(controls, 'scale')
      x.set(0); y.set(0); scale.set(1)
      scaleTargetRef.current = 1
      handledTokenRef.current = settleToken
      return
    }
    const primaryKey = vertical ? 'y' : 'x'
    const orthoKey = vertical ? 'x' : 'y'
    const primary = vertical ? y : x
    const ortho = vertical ? x : y
    stopMotionAxis(controls, orthoKey)
    ortho.set(0)

    const nextScale = dragActive && dragging ? 1.016 : 1
    if (scaleTargetRef.current !== nextScale) {
      scaleTargetRef.current = nextScale
      stopMotionAxis(controls, 'scale')
      controls.scale = animate(scale, nextScale, { duration: dragging ? 0.14 : DROP_SETTLE_DURATION, ease: UI_EASE_OUT })
    }

    if (dragActive) {
      stopMotionAxis(controls, primaryKey)
      if (dragging) {
        primary.set(shift)
      } else {
        // Episode 005 · Wave-attenuated dynamic avoidance around drop slot:
        // nudge = 10px * 0.7^n, stagger delay = 24ms * n (both horizontal & vertical).
        const layer = Math.max(0, dragDistance - 1)
        const waveNudge = dragDirection !== 0 && dragDistance > 0 ? dragDirection * 10 * Math.pow(0.7, layer) : 0
        const waveDelay = dragDistance > 0 ? layer * 0.024 : 0
        controls[primaryKey] = animate(primary, shift + waveNudge, {
          ...columnSiblingTransition[primaryKey],
          delay: waveDelay,
        })
      }
      return
    }

    if (settleToken === handledTokenRef.current) return
    handledTokenRef.current = settleToken
    const oldCenter = settleRef.current?.centers.get(id)
    const node = nodeRef.current
    const slotCenter = node ? (vertical ? node.offsetTop + node.offsetHeight / 2 : node.offsetLeft + node.offsetWidth / 2) : 0
    const delta = oldCenter != null && node ? oldCenter - slotCenter : 0
    stopMotionAxis(controls, primaryKey)
    if (Math.abs(delta) >= 0.5) {
      primary.set(delta)
      controls[primaryKey] = animate(primary, 0, { duration: DROP_SETTLE_DURATION, ease: UI_EASE_OUT })
    } else {
      primary.set(0)
    }
  }, [dragActive, dragDirection, dragDistance, dragging, id, reduce, scale, settleRef, settleToken, shift, vertical, x, y])

  useEffect(() => () => {
    stopMotionAxis(controlsRef.current, 'x')
    stopMotionAxis(controlsRef.current, 'y')
    stopMotionAxis(controlsRef.current, 'scale')
  }, [])

  return (
    <motion.div
      ref={nodeRef}
      className={className}
      data-mission-column-id={id}
      data-solo-empty-todo={soloEmptyTodo ? 'true' : undefined}
      style={{ x, y, scale, ...(dragging || settling ? { zIndex: 12 } : {}) }}
    >
      {children}
    </motion.div>
  )
})
/** Enter + exit of the in-card confirmation sheet. */
export const sheetTransition: Transition = { duration: MOTION_DUR.med, ease: MOTION_EASE }
/** Presence variants for the in-task dialogue motion (M1–M4). All values use the seconds
 * mirror above; only opacity, y, scale (0.9→1, no overshoot) and height are animated. */
export const dialogueMotion = {
  /** Round "back to bottom" button: opacity + y 4→0, slow 240ms. */
  bottomButton: { initial: { opacity: 0, y: 4 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0, y: 4 } },
  /** Primary action slot icon: cross-fade with a slight scale-in, fast 120ms, no overshoot. */
  slotIcon: { initial: { opacity: 0, scale: 0.9 }, animate: { opacity: 1, scale: 1 }, exit: { opacity: 0, scale: 0.9 } },
  /** Running strip / collapsible content: height + opacity, med 180ms for the strip, slow for content. */
  strip: { initial: { opacity: 0, height: 0 }, animate: { opacity: 1, height: 'auto' }, exit: { opacity: 0, height: 0 } },
} as const

/** Duration / ease for a specific dialogue variant; reduced motion keeps the presence but skips transform. */
export function dialogueTransition(key: 'bottomButton' | 'slotIcon' | 'strip' | 'content', reduce: boolean): Transition {
  if (reduce) return instantTransition
  const duration = key === 'slotIcon' ? MOTION_DUR.fast : key === 'strip' ? MOTION_DUR.med : MOTION_DUR.slow
  return { duration, ease: MOTION_EASE }
}

/** initial / animate / exit target for the confirmation sheet (mirrors the sheet-in keyframes). */
export const sheetMotion = {
  initial: { opacity: 0, y: 4 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: 4 },
} as const

/** Reduced motion: instant (no JS transform), while still keeping AnimatePresence's exit callback. */
export const instantTransition: Transition = { duration: 0 }

// The Motion hook snapshots the OS preference at mount. Keep mounted boards
// in sync when the OS changes, independently of the local appearance switch.
function motionPreference() {
  const query = typeof window !== 'undefined' ? window.matchMedia?.('(prefers-reduced-motion: reduce)') : undefined
  return {
    read: () => !!query?.matches,
    subscribe(refresh: () => void) {
      query?.addEventListener('change', refresh)
      return () => query?.removeEventListener('change', refresh)
    },
  }
}

export function useReduceMotion(): boolean {
  const local = useSyncExternalStore(subscribeAppearance, getMotionPreference, getMotionPreference)
  const media = useMemo(motionPreference, [])
  const system = useSyncExternalStore(media.subscribe, media.read, () => false)
  return local || system
}

/** Sheet presence props: CSS `sheet-in` still handles enter; Motion only keeps the exit alive. */
export function sheetPresence(reduce: boolean) {
  return {
    initial: reduce ? false : sheetMotion.initial,
    animate: sheetMotion.animate,
    exit: sheetMotion.exit,
    transition: reduce ? instantTransition : sheetTransition,
  }
}

/** Side peek panel: slides in from its right anchor (opacity 0 + translateX(16px) → rest,
 * standard 0.2s, ease-out); exit travels half as far (translateX(8px)) in fast 0.15s.
 * Reduced motion keeps only the fade. One stable key on the panel ⇒ switching cards swaps
 * content in place without replaying the enter. */
export function peekPanelMotion(reduce: boolean) {
  const slide = (px: number) => (reduce ? 'translateX(0px)' : `translateX(${px}px)`)
  return {
    initial: { opacity: 0, transform: slide(16) },
    animate: { opacity: 1, transform: 'translateX(0px)', transition: { duration: UI_MOTION_DURATION.standard, ease: UI_EASE_OUT } },
    exit: { opacity: 0, transform: slide(8), transition: { duration: UI_MOTION_DURATION.fast, ease: UI_EASE_OUT } },
  }
}

export { AnimatePresence, motion }
