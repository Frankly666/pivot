import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/utils'

/* Port of /workspace/multica/packages/ui/components/ui/button.tsx:9-90.
 * The donor's cva recipe is expressed as class strings on `data-slot` /
 * `data-variant` / `data-size`; styles/multica-primitives.css implements those
 * attributes verbatim. `cn` is the donor's clsx + tailwind-merge (see
 * vendor/multica/components/cn.ts), so conflicts in `className` are resolved
 * by the same conflict groups. `data-*` come after the spread, as upstream. */
const buttonBase =
  'group/button inline-flex shrink-0 items-center justify-center rounded-button border border-transparent bg-clip-padding text-body font-medium whitespace-nowrap transition-[color,background-color,border-color,box-shadow,translate] outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 active:not-aria-[haspopup]:translate-y-px disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*=\'size-\'])]:size-4.5'

const variants: Record<string, string> = {
  default: 'bg-primary text-primary-foreground hover:bg-primary/90 active:bg-primary/80',
  outline: 'border-border bg-background hover:bg-muted hover:text-foreground active:bg-surface-selected aria-expanded:bg-muted aria-expanded:text-foreground dark:border-input dark:bg-input/30 dark:hover:bg-input/50 dark:active:bg-input/65',
  brand: 'border-brand bg-brand text-brand-foreground hover:bg-brand/90 hover:text-brand-foreground active:bg-brand/85 aria-expanded:bg-brand/90 aria-expanded:text-brand-foreground',
  brandSubtle: 'border-brand/28 bg-brand/7 text-foreground hover:bg-brand/12 hover:text-foreground active:bg-brand/16 aria-expanded:bg-brand/12 aria-expanded:text-foreground dark:border-brand/45 dark:bg-brand/12 dark:hover:bg-brand/18 dark:active:bg-brand/24 dark:aria-expanded:bg-brand/18',
  secondary: 'bg-secondary text-secondary-foreground hover:bg-secondary/80 active:bg-secondary/65 aria-expanded:bg-secondary aria-expanded:text-secondary-foreground',
  ghost: 'hover:bg-muted hover:text-foreground active:bg-surface-selected aria-expanded:bg-muted aria-expanded:text-foreground dark:hover:bg-muted/50 dark:active:bg-muted/70',
  destructive: 'bg-destructive/10 text-destructive hover:bg-destructive/20 active:bg-destructive/25 focus-visible:border-destructive/40 focus-visible:ring-destructive/20 dark:bg-destructive/20 dark:hover:bg-destructive/30 dark:active:bg-destructive/35 dark:focus-visible:ring-destructive/40',
  link: 'text-primary underline-offset-4 hover:underline',
}

const sizes: Record<string, string> = {
  default: 'h-[var(--button-height-default)] gap-[var(--button-gap-default)] px-[var(--button-padding-default)] has-data-[icon=inline-end]:pr-[max(0px,calc(var(--button-padding-default)-0.125rem))] has-data-[icon=inline-start]:pl-[max(0px,calc(var(--button-padding-default)-0.125rem))]',
  xs: 'h-[var(--button-height-xs)] gap-[var(--button-gap-xs)] rounded-button-sm px-[var(--button-padding-xs)] text-caption in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-[max(0px,calc(var(--button-padding-xs)-0.125rem))] has-data-[icon=inline-start]:pl-[max(0px,calc(var(--button-padding-xs)-0.125rem))] [&_svg:not([class*=\'size-\'])]:size-3.5',
  sm: 'h-[var(--button-height-sm)] gap-[var(--button-gap-sm)] rounded-button-sm px-[var(--button-padding-sm)] text-label in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-[max(0px,calc(var(--button-padding-sm)-0.25rem))] has-data-[icon=inline-start]:pl-[max(0px,calc(var(--button-padding-sm)-0.25rem))] [&_svg:not([class*=\'size-\'])]:size-4',
  lg: 'h-[var(--button-height-lg)] gap-[var(--button-gap-lg)] px-[var(--button-padding-lg)] has-data-[icon=inline-end]:pr-[calc(var(--button-padding-lg)+0.125rem)] has-data-[icon=inline-start]:pl-[calc(var(--button-padding-lg)+0.125rem)]',
  icon: 'size-[var(--button-height-default)]',
  'icon-xs': 'size-[var(--button-height-xs)] rounded-button-sm in-data-[slot=button-group]:rounded-lg [&_svg:not([class*=\'size-\'])]:size-3',
  'icon-sm': 'size-[var(--button-height-sm)] rounded-button-sm in-data-[slot=button-group]:rounded-lg',
  'icon-lg': 'size-[var(--button-height-lg)]',
}

export const buttonVariants = (opts?: { variant?: string; size?: string; className?: string }) =>
  cn(buttonBase, variants[opts?.variant ?? 'default'] ?? '', sizes[opts?.size ?? 'default'] ?? '', opts?.className)

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: string; size?: string; focusableWhenDisabled?: boolean
}>(function Button({ className, variant = 'default', size = 'default', focusableWhenDisabled = false, disabled, ...props }, ref) {
  /* donor button.tsx wraps @base-ui/react/button's `focusableWhenDisabled`
   * (utils/useFocusableWhenDisabled.js): with a reason to show, the native
   * `disabled` becomes `aria-disabled` so the TooltipTrigger can still hover.
   * The port's plain <button> reproduces exactly those additional props. */
  return <button ref={ref} type="button" {...props}
    disabled={focusableWhenDisabled ? undefined : disabled}
    aria-disabled={focusableWhenDisabled && disabled ? true : props['aria-disabled']}
    data-slot="button" data-variant={variant} data-size={size}
    className={buttonVariants({ variant, size, className })} />
})
