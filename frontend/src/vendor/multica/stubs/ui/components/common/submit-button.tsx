import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/utils'
import { ArrowUp, Loader2 } from 'lucide-react'
/** Port of /workspace/multica/packages/ui/components/common/submit-button.tsx:70-133.
 *  Donor Button size="icon-sm" is the shared 24px icon button; `rounded-full`
 *  is explicitly allowed for this one round control. The three icon layers
 *  cross-fade with `iconLayerClass` (opacity+transform, 150ms, donor ease), the
 *  loading layer spins, and pointer/mouse down keep focus in the composer.
 *  `QUIET_SEND_CLASS` (composer-frame.tsx:15) is passed in as className. */
const iconLayerClass =
  'col-start-1 row-start-1 flex items-center justify-center transition-[opacity,transform] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none'

export const SubmitButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { loading?: boolean; busy?: boolean; ariaLabel?: string; tooltip?: any; disabledReason?: string }>(
  function SubmitButton({ className, children, loading, busy, ariaLabel, tooltip: _tip, disabledReason: _dr, onClick, ...props }, ref) {
    const mode = loading || busy ? 'loading' : 'send'
    const isDisabled = !!(props.disabled || loading || busy)
    return <button ref={ref} type="submit" aria-label={ariaLabel ?? '发送'}
      aria-busy={mode === 'loading' ? true : undefined}
      onPointerDown={(e) => e.preventDefault()} onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      className={cn('inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground', className)}
      {...props} disabled={isDisabled}>
      <span className="grid place-items-center" aria-hidden="true">
        <span className={cn(iconLayerClass, mode === 'loading' ? 'scale-100 opacity-100' : 'pointer-events-none scale-75 opacity-0')}>
          <Loader2 className={cn('size-3.5', mode === 'loading' && 'animate-spin motion-reduce:animate-none')} />
        </span>
        <span className={cn(iconLayerClass, mode === 'send' ? 'scale-100 opacity-100' : 'pointer-events-none scale-75 opacity-0')}>
          {children ?? <ArrowUp size={14} className="size-3.5" aria-hidden="true" />}
        </span>
      </span>
    </button>
  })
