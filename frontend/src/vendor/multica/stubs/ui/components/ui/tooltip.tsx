import type { ReactNode } from 'react'

export function Tooltip({ children }: { children: ReactNode }) { return <>{children}</> }
export function TooltipTrigger({ children, render, asChild: _a, ...props }: { children?: ReactNode; render?: ReactNode; asChild?: boolean; [k: string]: unknown }) {
  return <>{render ?? <span {...props}>{children}</span>}</>
}
/** Port of /workspace/multica/packages/ui/components/ui/tooltip.tsx:84-136.
 *  The donor wraps `TooltipContent` in `TooltipPrimitive.Portal`: the absolute
 *  timestamp is NOT in the comment card's DOM/text flow, it is a floating popup
 *  that only mounts on hover. The port has no Base UI tooltip runtime, so it
 *  emits nothing in the card and publishes the same copy as a `title` on the
 *  trigger (comment-card.tsx:968/1682, icon-button.tsx:26). F7: this removes
 *  the sr-only substitute whose absolute date leaked into `innerText`. */
export function TooltipContent({ children: _children }: { children?: ReactNode; side?: string }) {
  return null
}
