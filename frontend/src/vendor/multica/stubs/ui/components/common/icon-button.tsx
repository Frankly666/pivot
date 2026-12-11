import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/utils'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'

/** Port of /workspace/multica/packages/ui/components/common/icon-button.tsx:37-90.
 *  The donor mounts a full Tooltip root whose Trigger renders its Button with
 *  `aria-label={label}`; the port's tooltip stubs render the content as
 *  `sr-only`, so the accessible name also goes on `title` (the same donor
 *  wording, no invented text). Variant/size are published as the donor's
 *  `data-slot` / `data-variant` / `data-size` contract, which
 *  styles/multica-primitives.css already implements from button.tsx's recipe. */
export const IconButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string
  variant?: string
  size?: string
  shortcut?: unknown
  disabledReason?: unknown
  tooltipSide?: unknown
}>(function IconButton({ className, label, variant = 'ghost', size = 'icon-sm',
  shortcut: _s, disabledReason: _d, tooltipSide: _t, ...props }, ref) {
  return (
    <Tooltip>
      <TooltipTrigger render={
        <button ref={ref} type="button" {...props}
          data-slot="button" data-variant={variant} data-size={size}
          aria-label={label} title={label}
          className={cn('aria-disabled:opacity-50 aria-disabled:cursor-not-allowed aria-disabled:active:translate-y-0', className)} />
      } />
      <TooltipContent side="top">{label}</TooltipContent>
    </Tooltip>
  )
})
