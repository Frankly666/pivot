import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/utils'
import { ArrowUp } from 'lucide-react'
/** SA-58: donor CommentInput's send button (QUIET_SEND_CLASS toolbar). */
export const SubmitButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { loading?: boolean; busy?: boolean; ariaLabel?: string; tooltip?: any; disabledReason?: string }>(
  function SubmitButton({ className, children, loading: _l, busy: _b, ariaLabel, tooltip: _tip, disabledReason: _dr, ...props }, ref) {
    return <button ref={ref} type="submit" aria-label={ariaLabel ?? '发送'} className={cn('inline-flex size-6 shrink-0 items-center justify-center rounded-md bg-primary text-primary-foreground', className)} {...props}>
      {children ?? <ArrowUp size={14} className="size-3.5" aria-hidden="true" />}
    </button>
  })
