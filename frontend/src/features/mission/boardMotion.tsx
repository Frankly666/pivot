/* Shared motion rhythm for the mission board.
 * --dur-fast: 120ms, --dur-med: 180ms, --dur-slow: 240ms; --ease-out: cubic-bezier(0.2, 0.8, 0.2, 1).
 * Motion runs JS transforms, so it cannot read CSS vars; mirror them as seconds here and nowhere else.
 */
import { AnimatePresence, motion, useReducedMotion, type Transition } from 'motion/react'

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

/** Layout FLIP for cards (including cross-column layoutId handoff) and sibling reflow. */
export const cardLayoutTransition: Transition = {
  layout: { type: 'tween', duration: UI_MOTION_DURATION.standard, ease: UI_EASE_OUT },
  opacity: { type: 'tween', duration: UI_MOTION_DURATION.standard, ease: UI_EASE_OUT },
}
/** Column drag: follow the pointer with no tween; on drop the order commit is a 240ms
 * layout FLIP for the source AND its sibling columns (no x→0 + DOM swap double offset). */
export const columnLayoutTransition = {
  x: { duration: 0 },
  layout: { duration: DROP_SETTLE_DURATION, ease: UI_EASE_OUT },
} as const satisfies Transition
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

/** Motion runs JS transforms, so CSS `animation: none` cannot reach it — read the OS setting here. */
export const useReduceMotion = (): boolean => useReducedMotion() ?? false

/** Refcount so sibling reflow + the jumping card keep overflow open for the whole Play. */
let layoutFlyingCount = 0
let layoutFlyingTimer: ReturnType<typeof setTimeout> | null = null

function setBoardCardLayoutFlying(active: boolean) {
  if (typeof document === 'undefined') return
  const board = document.querySelector<HTMLElement>('[data-mission-board]')
  if (!board) return
  if (active) {
    layoutFlyingCount += 1
    if (layoutFlyingTimer) {
      clearTimeout(layoutFlyingTimer)
      layoutFlyingTimer = null
    }
    board.setAttribute('data-card-layout-flying', 'true')
    return
  }
  layoutFlyingCount = Math.max(0, layoutFlyingCount - 1)
  if (layoutFlyingCount > 0) return
  // Hold a beat past the FLIP duration so the last paint is not clipped as overflow restores.
  layoutFlyingTimer = setTimeout(() => {
    layoutFlyingTimer = null
    if (layoutFlyingCount === 0) board.removeAttribute('data-card-layout-flying')
  }, Math.round(UI_MOTION_DURATION.standard * 1000) + 40)
}


/** Call before a status change that will remount a card in another column, so the
 * first projected frame is not clipped before onLayoutAnimationStart runs. */
export function armBoardCardLayoutFlying() {
  setBoardCardLayoutFlying(true)
}

/** Card layout props: stable layoutId, calm 240ms reflow, no projection when reduced motion is on.
 * Cross-column Play must open `.col__scroll` overflow (see mission.css) or the gutter is clipped. */
export function cardLayout(id: string, reduce: boolean) {
  if (reduce) return { layout: false as const }
  return {
    layout: true as const,
    layoutId: `mission-card:${id}`,
    transition: cardLayoutTransition,
    onLayoutAnimationStart: () => setBoardCardLayoutFlying(true),
    onLayoutAnimationComplete: () => setBoardCardLayoutFlying(false),
  }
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

/** Card enter into / leave from a column: enter fast 0.15s ease-out, exit micro 0.1s ease-in,
 * opacity only (no displacement in the source column recipe). */
export function cardPresenceMotion(reduce: boolean) {
  if (reduce) return { initial: false as const }
  return {
    initial: { opacity: 0 },
    animate: { opacity: 1, transition: { duration: UI_MOTION_DURATION.fast, ease: UI_EASE_OUT } },
    exit: { opacity: 0, transition: { duration: UI_MOTION_DURATION.micro, ease: UI_EASE_IN } },
  }
}

export { AnimatePresence, motion }
