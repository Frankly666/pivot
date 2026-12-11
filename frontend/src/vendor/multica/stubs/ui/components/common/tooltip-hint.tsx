import type { ReactElement, ReactNode } from 'react'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'

/** Port of /workspace/multica/packages/ui/components/common/tooltip-hint.tsx:17-39.
 *  Tooltip for a control that keeps its own element and styling; the child
 *  must carry its own accessible name. A null/empty label renders the child
 *  alone. `JumpToLatestButton` wraps its round button in this, so the label
 *  is a donor Portal popup, not a parent `<span title>`. */
export function TooltipHint({ label, shortcut, side = 'top', children }: {
  label: ReactNode; shortcut?: ReactNode; side?: 'top' | 'bottom' | 'left' | 'right'; children: ReactElement
}) {
  if (label == null || label === false || label === '') return children
  return (
    <Tooltip>
      <TooltipTrigger render={children} />
      <TooltipContent side={side}>{label}{shortcut}</TooltipContent>
    </Tooltip>
  )
}
