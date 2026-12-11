import { forwardRef, useId, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { cn } from '../../lib/utils'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'

/** Port of /workspace/multica/packages/ui/components/common/icon-button.tsx:37-90.
 *  Icon-only button that always carries a visible tooltip (donor's Portal
 *  popup) and an accessible name. The donor renders its Button as
 *  `TooltipTrigger`'s `render` target; here the port's `Button` recipe lives on
 *  `data-slot` / `data-variant` / `data-size` (styles/multica-primitives.css).
 *  No native `title`: donor `aria-label={label}` plus the popup describe it,
 *  and a natively disabled button with a `disabledReason` switches to
 *  `aria-disabled` so it can still hover its tooltip. */
export const IconButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string
  variant?: string
  size?: string
  shortcut?: ReactNode
  disabledReason?: ReactNode
  tooltipSide?: 'top' | 'bottom' | 'left' | 'right'
}>(function IconButton({ className, label, variant = 'ghost', size = 'icon-sm',
  shortcut, disabledReason, tooltipSide = 'top', disabled, ...props }, ref) {
  const reasonId = useId()
  const showReason = !!disabled && disabledReason != null && disabledReason !== false
  return (
    <Tooltip>
      <TooltipTrigger render={
        <button ref={ref} type="button" {...props}
          disabled={showReason ? undefined : disabled}
          aria-disabled={showReason ? true : props['aria-disabled']}
          data-slot="button" data-variant={variant} data-size={size}
          aria-label={label}
          aria-describedby={showReason ? reasonId : props['aria-describedby']}
          className={cn('aria-disabled:opacity-50 aria-disabled:cursor-not-allowed aria-disabled:active:translate-y-0', className)}>
          {props.children}
          {showReason ? <span id={reasonId} className="sr-only">{disabledReason}</span> : null}
        </button>
      } />
      <TooltipContent side={tooltipSide}>
        {showReason ? disabledReason : <>{label}{shortcut}</>}
      </TooltipContent>
    </Tooltip>
  )
})
