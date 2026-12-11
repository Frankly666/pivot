import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/utils'
import { ArrowUp, Loader2, Square } from 'lucide-react'
import { Button } from '../ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import type { ReactNode, SyntheticEvent } from 'react'

/** Verbatim port of /workspace/multica/packages/ui/components/common/submit-button.tsx:70-133.
 *  The donor uses `<Button size="icon-sm">` (28px `--button-height-sm`,
 *  `[&_svg:not([class*='size-'])]:size-4.5` = 18px) and lets the Button's own
 *  default variant supply `bg-primary text-primary-foreground`. `QUIET_SEND_CLASS`
 *  (composer-frame.tsx:15) is passed in as className; `cn` resolves its
 *  `disabled:bg-muted` against the base recipe exactly as upstream tailwind-merge
 *  does. The three icon layers cross-fade with `iconLayerClass` (150ms donor ease),
 *  the loading layer spins, and pointer/mouse down keep focus in the composer. */
const iconLayerClass =
  'col-start-1 row-start-1 flex items-center justify-center transition-[opacity,transform] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none'

function keepFocusInComposer(event: SyntheticEvent<HTMLButtonElement>) {
  event.preventDefault()
}

export const SubmitButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  loading?: boolean; busy?: boolean; running?: boolean; onStop?: () => void
  ariaLabel?: string; stopAriaLabel?: string; tooltip?: ReactNode; stopTooltip?: ReactNode
  disabledReason?: ReactNode; className?: string
}>(function SubmitButton({ className, children, loading, busy, running, onStop, ariaLabel, stopAriaLabel, tooltip, stopTooltip: _st, disabledReason, onClick, ...props }, ref) {
  const mode = running ? 'stop' : loading || busy ? 'loading' : 'send'
  const isDisabled = !running && !!(props.disabled || loading || busy)
  const showReason = !running && isDisabled && !loading && disabledReason != null && disabledReason !== false
  const button = (
    <Button ref={ref} size="icon-sm"
      className={cn(
        // eslint-disable-next-line no-restricted-syntax -- composer send button, the one round button
        'rounded-full',
        showReason && 'aria-disabled:opacity-50 aria-disabled:cursor-not-allowed aria-disabled:active:translate-y-0',
        !running && className,
      )}
      disabled={isDisabled}
      focusableWhenDisabled={showReason}
      {...(!running && busy && !showReason ? { 'aria-disabled': true } : {})}
      aria-busy={!running && (loading || busy) ? true : undefined}
      onPointerDown={keepFocusInComposer} onMouseDown={keepFocusInComposer}
      onClick={running ? onStop : onClick}
      aria-label={running ? stopAriaLabel : ariaLabel}
    >
      <span className="grid place-items-center" aria-hidden="true">
        <span className={cn(iconLayerClass, mode === 'stop' ? 'scale-100 opacity-100' : 'pointer-events-none scale-75 opacity-0')}>
          <Square className="fill-current" />
        </span>
        <span className={cn(iconLayerClass, mode === 'loading' ? 'scale-100 opacity-100' : 'pointer-events-none scale-75 opacity-0')}>
          <Loader2 className={cn(mode === 'loading' && 'animate-spin motion-reduce:animate-none')} />
        </span>
        <span className={cn(iconLayerClass, mode === 'send' ? 'scale-100 opacity-100' : 'pointer-events-none scale-75 opacity-0')}>
          {children ?? <ArrowUp />}
        </span>
      </span>
    </Button>
  )
  const tooltipContent = running ? _st : showReason ? disabledReason : tooltip
  if (!tooltipContent) return button
  return <Tooltip><TooltipTrigger render={button} /><TooltipContent side="top">{tooltipContent}</TooltipContent></Tooltip>
})
