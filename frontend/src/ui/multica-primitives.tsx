/* SA-47 · Shared Multica UI primitive ports (React wrappers, no new stack).
 *
 * Donors (read and copied, utility slots + variants + data attributes):
 *   /workspace/multica/packages/ui/components/ui/button.tsx       → McButton / mcButtonProps
 *   /workspace/multica/packages/ui/components/ui/input.tsx        → McInput
 *   /workspace/multica/packages/ui/components/ui/badge.tsx       → McBadge / mcBadgeProps
 *   /workspace/multica/packages/ui/components/ui/sheet.tsx       → McSheetOverlay / McSheetContent / McSheet*
 *   /workspace/multica/packages/ui/components/ui/dialog.tsx      → McDialogOverlay / McDialogContent / McDialog*
 *   /workspace/multica/packages/ui/components/ui/popover.tsx     → McPopoverContent / McPopover*
 *   /workspace/multica/packages/ui/components/ui/tooltip.tsx     → McTooltipContent
 *   /workspace/multica/packages/ui/components/ui/separator.tsx   → McSeparator
 *   /workspace/multica/packages/ui/components/ui/kbd.tsx         → McKbd / McKbdGroup
 *   /workspace/multica/packages/ui/components/ui/switch.tsx      → McSwitch
 *   /workspace/multica/packages/ui/components/ui/field.tsx       → McField* (text recipes only)
 *   /workspace/multica/packages/ui/components/common/icon-button.tsx → McIconButton
 *
 * Pivot has no @base-ui / class-variance-authority / Tailwind. These wrappers emit
 * plain DOM with the donor's `data-slot` / `data-variant` / `data-size` / `data-side`
 * contract; the recipes live in ../styles/multica-primitives.css, which reads --mc-* tokens
 * from ../styles/multica-tokens.css. Import MULTICA_PRIMITIVES_CSS from a style entry, or
 * `import '../styles/multica-primitives.css'` once in main.tsx (already wired there).
 *
 * SA-44 (activity feed), SA-45 (settings tab IA), SA-46 (worker page) can import these
 * instead of re-skinning Pivot's .pivot-btn / .chip. No invented values here.
 */

import type {
  ButtonHTMLAttributes,
  HTMLAttributes,
  InputHTMLAttributes,
  ReactNode,
  Ref,
} from 'react'

/** CSS entry other tasks can import when they opt into the ported primitives. */
export const MULTICA_PRIMITIVES_CSS = '../styles/multica-primitives.css'
export const MULTICA_TOKENS_CSS = '../styles/multica-tokens.css'

/* ── button.tsx ── */
export type McButtonVariant = 'default' | 'outline' | 'brand' | 'brandSubtle' | 'secondary' | 'ghost' | 'destructive' | 'link'
export type McButtonSize = 'default' | 'xs' | 'sm' | 'lg' | 'icon' | 'icon-xs' | 'icon-sm' | 'icon-lg'

/** The donor's data-slot/data-variant/data-size contract as plain props. */
export function mcButtonProps(variant: McButtonVariant = 'default', size: McButtonSize = 'default') {
  return { 'data-slot': 'button', 'data-variant': variant, 'data-size': size } as const
}

export function McButton({
  variant = 'default', size = 'default', className, children, ref, type = 'button', ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: McButtonVariant
  size?: McButtonSize
  children?: ReactNode
  ref?: Ref<HTMLButtonElement>
}) {
  return (
    <button
      ref={ref}
      type={type}
      className={className}
      {...mcButtonProps(variant, size)}
      {...rest}
    >
      {children}
    </button>
  )
}

/** common/icon-button.tsx: always carries an accessible name (and a tooltip in the donor). */
export function McIconButton({
  label, size = 'icon-sm', variant = 'ghost', className, children, ref, type = 'button', ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string
  size?: McButtonSize
  variant?: McButtonVariant
  children?: ReactNode
  ref?: Ref<HTMLButtonElement>
}) {
  return (
    <McButton
      ref={ref}
      type={type}
      className={className}
      variant={variant}
      size={size}
      aria-label={label}
      title={label}
      {...rest}
    >
      {children}
    </McButton>
  )
}

/* ── input.tsx ── */
export function McInput({ className, ref, ...rest }: InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement> }) {
  return <input ref={ref} className={className} data-slot="input" {...rest} />
}

/* ── badge.tsx ── */
export type McBadgeVariant = 'default' | 'secondary' | 'destructive' | 'outline' | 'ghost' | 'link'

export function mcBadgeProps(variant: McBadgeVariant = 'default') {
  return { 'data-slot': 'badge', 'data-variant': variant } as const
}

export function McBadge({
  variant = 'default', className, children, ...rest
}: HTMLAttributes<HTMLSpanElement> & { variant?: McBadgeVariant; children?: ReactNode }) {
  return <span className={className} {...mcBadgeProps(variant)} {...rest}>{children}</span>
}

/* ── sheet.tsx ── */
export type McSheetSide = 'top' | 'right' | 'bottom' | 'left'

export function McSheetOverlay({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="sheet-overlay" {...rest} />
}
export function McSheetContent({ side = 'right', className, children, ...rest }: HTMLAttributes<HTMLDivElement> & { side?: McSheetSide; children?: ReactNode }) {
  return <div className={className} data-slot="sheet-content" data-side={side} {...rest}>{children}</div>
}
export function McSheetHeader({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="sheet-header" {...rest}>{children}</div>
}
export function McSheetFooter({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="sheet-footer" {...rest}>{children}</div>
}
export function McSheetTitle({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="sheet-title" {...rest}>{children}</div>
}
export function McSheetDescription({ className, children, ...rest }: HTMLAttributes<HTMLParagraphElement>) {
  return <p className={className} data-slot="sheet-description" {...rest}>{children}</p>
}

/* ── dialog.tsx / popover.tsx / tooltip.tsx ── */
export function McDialogOverlay({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="dialog-overlay" {...rest} />
}
export function McDialogContent({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="dialog-content" {...rest}>{children}</div>
}
export function McDialogHeader({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="dialog-header" {...rest}>{children}</div>
}
export function McDialogTitle({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="dialog-title" {...rest}>{children}</div>
}
export function McDialogDescription({ className, children, ...rest }: HTMLAttributes<HTMLParagraphElement>) {
  return <p className={className} data-slot="dialog-description" {...rest}>{children}</p>
}
export function McPopoverContent({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="popover-content" {...rest}>{children}</div>
}
export function McPopoverHeader({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="popover-header" {...rest}>{children}</div>
}
export function McPopoverTitle({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="popover-title" {...rest}>{children}</div>
}
export function McPopoverDescription({ className, children, ...rest }: HTMLAttributes<HTMLParagraphElement>) {
  return <p className={className} data-slot="popover-description" {...rest}>{children}</p>
}
export function McTooltipContent({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="tooltip-content" {...rest}>{children}</div>
}

/* ── separator.tsx / kbd.tsx / switch.tsx ── */
export function McSeparator({ orientation = 'horizontal', className, ...rest }: HTMLAttributes<HTMLDivElement> & { orientation?: 'horizontal' | 'vertical' }) {
  return <div className={className} data-slot="separator" data-orientation={orientation} {...rest} />
}
export function McKbd({ className, children, ...rest }: HTMLAttributes<HTMLElement>) {
  return <kbd className={className} data-slot="kbd" {...rest}>{children}</kbd>
}
export function McKbdGroup({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="kbd-group" {...rest}>{children}</div>
}
/** switch.tsx: data-checked / data-unchecked drive the thumb + track recipes. */
export function McSwitch({ size = 'default', checked = false, disabled = false, className, ...rest }: HTMLAttributes<HTMLButtonElement> & {
  size?: 'sm' | 'default'
  checked?: boolean
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      className={className}
      data-slot="switch"
      data-size={size}
      data-checked={checked ? '' : undefined}
      data-unchecked={checked ? undefined : ''}
      data-disabled={disabled ? '' : undefined}
      {...rest}
    >
      <span data-slot="switch-thumb" />
    </button>
  )
}

/* ── field.tsx (text recipes; useful for settings panes) ── */
export function McFieldSet({ className, children, ...rest }: HTMLAttributes<HTMLFieldSetElement>) {
  return <fieldset className={className} data-slot="field-set" {...rest}>{children}</fieldset>
}
export function McFieldTitle({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className} data-slot="field-title" {...rest}>{children}</div>
}
export function McFieldDescription({ className, children, ...rest }: HTMLAttributes<HTMLParagraphElement>) {
  return <p className={className} data-slot="field-description" {...rest}>{children}</p>
}
export function McFieldError({ className, children, ...rest }: HTMLAttributes<HTMLParagraphElement>) {
  return <p className={className} data-slot="field-error" {...rest}>{children}</p>
}
