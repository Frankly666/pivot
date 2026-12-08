// @ts-nocheck
import type { ReactNode } from 'react'
/** SA-58: donor CommentCardImpl puts its real body (data-find-unit / ReadonlyContent)
 *  inside this wrapper; render children so the donor DOM reaches the live tree. */
export function CollapsibleCommentBody({ children, ..._props }: { children?: ReactNode; [k: string]: any }) {
  return <>{children}</>
}
export function anchorCommentTopOnCollapse(..._args: any[]) { return null as any }
