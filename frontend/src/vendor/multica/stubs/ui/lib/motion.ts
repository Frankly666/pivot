/* Upstream values: /workspace/multica/packages/ui/lib/motion.ts:1-15.
 * The donor trees (comment-card.tsx / composer-dock.tsx) import this module, so
 * the constants must match upstream verbatim. `UI_EASE_OUT_CSS` is what upstream
 * `revealElement` (use-run-comment-motion.ts) eases with; the other symbols are
 * exported because this file stands in for the whole upstream module. */
export const UI_EASE_OUT = [0.23, 1, 0.32, 1] as const;
export const UI_EASE_IN = [0.4, 0, 1, 1] as const;
export const UI_EASE_OUT_CSS = "cubic-bezier(0.23, 1, 0.32, 1)";

export const UI_INDICATOR_SPRING = {
  type: "spring",
  stiffness: 500,
  damping: 38,
} as const;

export const UI_MOTION_DURATION = {
  micro: 0.1,
  fast: 0.15,
  standard: 0.2,
} as const;
