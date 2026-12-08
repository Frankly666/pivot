/* Shared motion rhythm for the mission board.
 * --dur-fast: 120ms, --dur-med: 180ms, --dur-slow: 240ms; --ease-out: cubic-bezier(0.2, 0.8, 0.2, 1).
 * Motion runs JS transforms, so it cannot read CSS vars; mirror them as seconds here and nowhere else.
 */
import { AnimatePresence, motion, useReducedMotion, type Transition } from 'motion/react'

/** Seconds mirror of tokens.css --dur-*; keep the two tables in sync. */
export const MOTION_DUR = { fast: 0.12, med: 0.18, slow: 0.24 } as const
/** Same curve as tokens.css --ease-out — calm deceleration, no overshoot/bounce. */
export const MOTION_EASE = [0.2, 0.8, 0.2, 1] as const

/** Layout FLIP for cards (including cross-column layoutId handoff) and sibling reflow. */
export const cardLayoutTransition: Transition = {
  layout: { type: 'tween', duration: MOTION_DUR.slow, ease: MOTION_EASE },
  opacity: { type: 'tween', duration: MOTION_DUR.slow, ease: MOTION_EASE },
}
/** Column drag: follow the pointer with no tween; on drop the order commit is a 240ms
 * layout FLIP for the source AND its sibling columns (no x→0 + DOM swap double offset). */
export const columnLayoutTransition = {
  x: { duration: 0 },
  layout: { duration: MOTION_DUR.slow, ease: MOTION_EASE },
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
  // Hold a beat past MOTION_DUR.slow so the last paint is not clipped as overflow restores.
  layoutFlyingTimer = setTimeout(() => {
    layoutFlyingTimer = null
    if (layoutFlyingCount === 0) board.removeAttribute('data-card-layout-flying')
  }, Math.round(MOTION_DUR.slow * 1000) + 40)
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

export { AnimatePresence, motion }
