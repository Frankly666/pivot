import { cloneElement, isValidElement, useEffect, useLayoutEffect, useRef, useState, type ReactElement, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { computeFloatingPosition, listenOutsideScrollDismiss } from './floatingCollision'
import './craft-popconfirm.css'

export function CraftPopconfirm({
  trigger,
  title = '确认此操作？',
  description,
  confirmLabel = '确认',
  cancelLabel = '取消',
  onConfirm,
  onCancel,
  danger = true,
}: {
  trigger: ReactElement
  title?: string
  description?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  onConfirm: () => void | Promise<void>
  onCancel?: () => void
  danger?: boolean
}) {
  const triggerRef = useRef<HTMLElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [position, setPosition] = useState({ left: 16, top: 16, maxHeight: 240, placement: 'bottom-start' })
  const close = () => { setOpen(false); onCancel?.(); requestAnimationFrame(() => triggerRef.current?.focus()) }
  const toggle = () => setOpen(value => !value)
  const enhanced = isValidElement(trigger) ? cloneElement(trigger as ReactElement<any>, {
    ref: triggerRef,
    'aria-expanded': open,
    'aria-haspopup': 'dialog',
    onClick: (event: React.MouseEvent) => { (trigger.props as { onClick?: (event: React.MouseEvent) => void }).onClick?.(event); if (!event.defaultPrevented) toggle() },
  }) : trigger

  useLayoutEffect(() => {
    if (!open || !triggerRef.current || !panelRef.current) return
    const update = () => {
      const triggerRect = triggerRef.current?.getBoundingClientRect()
      const panelRect = panelRef.current?.getBoundingClientRect()
      if (!triggerRect || !panelRect) return
      setPosition(computeFloatingPosition({
        trigger: triggerRect, floating: panelRect, viewport: { width: window.innerWidth, height: window.innerHeight },
        placement: 'bottom-start', inset: 16, gap: 8,
      }))
    }
    update()
    requestAnimationFrame(update)
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); close() } }
    const onPointer = (event: Event) => {
      const target = event.target as Node | null
      if (target && !panelRef.current?.contains(target) && !triggerRef.current?.contains(target)) close()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onPointer, true)
    const stopScroll = listenOutsideScrollDismiss(panelRef.current, close, triggerRef.current)
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('pointerdown', onPointer, true); stopScroll() }
  }, [open])

  const panel = open ? <div ref={panelRef} className="craft-popconfirm" role="dialog" aria-label={title}
    data-placement={position.placement} style={{ left: position.left, top: position.top, maxHeight: position.maxHeight }}>
    <strong className="craft-popconfirm__title">{title}</strong>
    {description && <p className="craft-popconfirm__description">{description}</p>}
    <div className="craft-popconfirm__actions">
      <button type="button" className="craft-popconfirm__cancel" onClick={close}>{cancelLabel}</button>
      <button type="button" className={`craft-popconfirm__confirm${danger ? ' craft-popconfirm__confirm--danger' : ''}`} onClick={() => { void onConfirm(); close() }}>{confirmLabel}</button>
    </div>
  </div> : null
  return <>{enhanced}{panel && typeof document !== 'undefined' ? createPortal(panel, document.body) : panel}</>
}
