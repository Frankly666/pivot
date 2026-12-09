// @ts-nocheck
/* Port of /workspace/multica/packages/views/issues/components/use-run-comment-motion.ts
 * (revealElement + useRunCommentMotion, lines 8-17 and 58-77) — WAAPI only, no
 * upstream queries. Two differences from upstream, both imports:
 *   @multica/core/appearance → ../stubs/core/appearance (prefersReducedMotion)
 *   @multica/ui/lib/motion   → ../stubs/ui/lib/motion   (UI_EASE_OUT_CSS / UI_MOTION_DURATION)
 * useNewRunIds / useRunAnimationVisibility / useRunDisclosureMotion are not
 * imported by any vendored file, so they are not ported. */
import { useLayoutEffect, useRef } from "react";
import { prefersReducedMotion } from "../../stubs/core/appearance";
import { UI_EASE_OUT_CSS, UI_MOTION_DURATION } from "../../stubs/ui/lib/motion";

export function revealElement(element: HTMLElement | null, duration: number, translate = 0) {
  if (!element?.animate) return;
  if (prefersReducedMotion()) return;
  return element.animate(
    translate
      ? [{ opacity: 0, transform: `translateY(${translate}px)` }, { opacity: 1, transform: "translateY(0)" }]
      : [{ opacity: 0 }, { opacity: 1 }],
    { duration, easing: UI_EASE_OUT_CSS },
  );
}

/** Animate observed changes only. A virtualized row's first mount is always still. */
export function useRunCommentMotion(entering: boolean, replyId: string | undefined, status: string) {
  const ref = useRef<HTMLDivElement>(null);
  const previous = useRef({ entering, replyId, status });
  useLayoutEffect(() => {
    const before = previous.current;
    previous.current = { entering, replyId, status };
    const animations: (Animation | undefined)[] = [];
    if (entering && !before.entering) {
      animations.push(revealElement(ref.current, UI_MOTION_DURATION.fast * 1000, 4));
    } else if (replyId && replyId !== before.replyId) {
      const body = Array.from(ref.current?.querySelectorAll<HTMLElement>("[data-comment-content]") ?? [])
        .find((element) => element.dataset.commentContent === replyId);
      animations.push(revealElement(body ?? null, UI_MOTION_DURATION.fast * 1000));
    } else if (status !== before.status) {
      animations.push(revealElement(ref.current?.querySelector("[data-run-status]") ?? null, UI_MOTION_DURATION.micro * 1000));
    }
    return () => { for (const animation of animations) animation?.cancel(); };
  }, [entering, replyId, status]);
  return ref;
}
