// @ts-nocheck
/* Port of /workspace/multica/packages/views/common/deferred-tooltip.tsx
 * (same recipe as packages/ui/components/common/deferred-tooltip.tsx).
 * The donor mounts the tooltip machinery only on first hover, then drives a
 * controlled Tooltip anchored to the preserved trigger element; the content
 * is the donor's Portal popup (see stubs/ui/components/ui/tooltip.tsx), not a
 * `title` attribute. */
import { cloneElement, useEffect, useRef, useState, type ReactNode } from 'react'
import { Tooltip, TooltipContent, TOOLTIP_OPEN_DELAY, isTooltipInstantPhase } from '../../../stubs/ui/components/ui/tooltip'

let keyPresses = 0
let keyListenerInstalled = false
function watchKeyPresses() {
  if (keyListenerInstalled) return
  keyListenerInstalled = true
  document.addEventListener('keydown', () => { keyPresses += 1 }, true)
}

export function DeferredTooltip({ trigger, content, side, shouldOpen, openOnFocus = false, contentClassName }: {
  trigger: any; content: ReactNode; side?: 'top' | 'bottom' | 'left' | 'right'
  shouldOpen?: (el: HTMLElement) => boolean; openOnFocus?: boolean; contentClassName?: string
}) {
  const anchorRef = useRef<HTMLElement | null>(null)
  const [warm, setWarm] = useState(false)
  const [open, setOpen] = useState(false)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const pointerFocusRef = useRef(false)
  const hoveringRef = useRef(false)
  const keyPressesAtHoverRef = useRef(0)
  const onNestedTriggerRef = useRef(false)

  const clearTimer = () => {
    if (timerRef.current !== null) { clearTimeout(timerRef.current); timerRef.current = null }
  }
  useEffect(() => clearTimer, [])

  const canOpen = () => {
    const el = anchorRef.current
    if (!el || onNestedTriggerRef.current) return false
    const popupOpen = el.hasAttribute('data-popup-open') ||
      (el.getAttribute('aria-expanded') === 'true' && (el.getAttribute('aria-haspopup') ?? 'false') !== 'false')
    if (popupOpen) return false
    return !shouldOpen || shouldOpen(el)
  }
  const armOpen = () => {
    clearTimer()
    timerRef.current = setTimeout(() => { if (canOpen()) setOpen(true) }, isTooltipInstantPhase() ? 0 : TOOLTIP_OPEN_DELAY)
  }
  const triggerRef = trigger.props.ref
  const element = cloneElement(trigger, {
    ref: (el: HTMLElement | null) => {
      anchorRef.current = el
      if (typeof triggerRef === 'function') triggerRef(el)
      else if (triggerRef) triggerRef.current = el
    },
    onPointerEnter: (e: any) => {
      trigger.props.onPointerEnter?.(e)
      if (openOnFocus) watchKeyPresses()
      hoveringRef.current = true
      keyPressesAtHoverRef.current = keyPresses
      setWarm(true)
      armOpen()
    },
    onPointerOver: (e: any) => {
      trigger.props.onPointerOver?.(e)
      const nested = e.target?.closest?.('[data-trigger="tooltip"]')
      const onNested = !!nested && nested !== anchorRef.current && !!anchorRef.current?.contains(nested)
      if (onNested === onNestedTriggerRef.current) return
      onNestedTriggerRef.current = onNested
      if (onNested) { clearTimer(); setOpen(false) } else armOpen()
    },
    onPointerLeave: (e: any) => {
      trigger.props.onPointerLeave?.(e)
      hoveringRef.current = false
      onNestedTriggerRef.current = false
      clearTimer()
      setOpen(false)
    },
    onPointerDown: (e: any) => {
      trigger.props.onPointerDown?.(e)
      pointerFocusRef.current = true
      setTimeout(() => { pointerFocusRef.current = false }, 0)
      clearTimer()
      setOpen(false)
    },
    ...(openOnFocus ? {
      onFocus: (e: any) => {
        trigger.props.onFocus?.(e)
        const fromPointer = pointerFocusRef.current
        pointerFocusRef.current = false
        const fromHover = hoveringRef.current && keyPresses === keyPressesAtHoverRef.current
        if (fromPointer || fromHover) return
        setWarm(true); clearTimer()
        if (canOpen()) setOpen(true)
      },
      onBlur: (e: any) => {
        trigger.props.onBlur?.(e)
        pointerFocusRef.current = false
        clearTimer(); setOpen(false)
      },
    } : {}),
  })
  return <>
    {element}
    {warm && <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipContent side={side} anchor={anchorRef} className={contentClassName}>{content}</TooltipContent>
    </Tooltip>}
  </>
}
