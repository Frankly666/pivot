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
  layout: { duration: MOTION_DUR.slow, ease: MOTION_EASE },
}
/** Enter + exit of the in-card confirmation sheet. */
export const sheetTransition: Transition = { duration: MOTION_DUR.med, ease: MOTION_EASE }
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

/** Card layout props: stable layoutId, calm 240ms reflow, no projection when reduced motion is on. */
export function cardLayout(id: string, reduce: boolean) {
  return reduce
    ? { layout: false as const }
    : { layout: true as const, layoutId: `mission-card:${id}`, transition: cardLayoutTransition }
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
