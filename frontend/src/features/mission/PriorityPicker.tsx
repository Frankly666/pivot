import { createPortal } from 'react-dom'
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Check, ChevronDown, Loader2 } from 'lucide-react'
import type { TaskPriority, WorkItemDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import type { ConsoleDispatch } from '../../registry/types'
import { isSessionGateCard } from './sessionGates'
import { triggerOptimisticShake } from '../../ui/waitingMotion'
import { highlightOption, usePopupRef } from '../../ui/usePopupMotion'
import { computeFloatingPosition, listenOutsideScrollDismiss } from '../../ui/floatingCollision'
import './priority.css'

const levels = [0, 1, 2, 3] as const
const names = ['紧急', '高', '普通', '低'] as const

export function PriorityIcon({ priority }: { readonly priority: number | 'auto' }) {
  return <svg className="card__priority-icon" data-mc="priority-icon" data-priority={String(priority)}
    viewBox="0 0 16 16" width="13.5" height="13.5" fill="currentColor" aria-hidden="true">
    {[4.5, 8.2, 12].map((height, index) => <rect key={index} x={1.75 + index * 4.75} y={14 - height}
      width="2.75" height={height} rx="1.1"
      opacity={priority === 'auto' ? 0.62 : priority === 3 ? (index === 0 ? 0.82 : 0.26) : index < 3 - priority ? 1 : 0.24} />)}
  </svg>
}

export interface PrioritySelection {
  value?: TaskPriority
  onChange: (value: TaskPriority | undefined) => void
  busy?: boolean
}

/** A native picker keeps desktop keyboard navigation and the phone's system sheet. */
export function PriorityPicker({ label, value, automatic, onChange, disabled, busy, pill, className, 'data-kernel-pill': kernelPill }: PrioritySelection & {
  label: string
  automatic?: boolean
  disabled?: boolean
  pill?: boolean
  className?: string
  'data-kernel-pill'?: string
}) {
  const id = useId()
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState<number | null>(null)
  const [placement, setPlacement] = useState<{ left: number; top: number; width: number; maxHeight: number; flip: boolean } | null>(null)
  const popup = usePopupRef(triggerRef,menuRef)
  const typed = useRef({ at: 0, text: '' })
  const options = automatic ? [undefined, ...levels] as const : levels
  const selected = options.findIndex(level => level === value)
  const current = selected >= 0 ? selected : automatic ? 0 : 0
  const canOpen = !disabled && !busy
  const title = value === undefined ? '自动（由系统判断）' : 'P' + value + ' ' + names[value]
  const classes = ['priority-field', pill ? 'priority-field--pill mission-peek__pill' : '', className ?? ''].filter(Boolean).join(' ')
  const close = (restore = true) => {
    setOpen(false)
    setActive(null)
    setPlacement(null)
    if (restore) triggerRef.current?.focus({ preventScroll: true })
  }
  const choose = (index: number) => {
    const level = options[index]
    close()
    if (level !== value) onChange(level)
  }
  const show = (last = false) => {
    if (!canOpen) return
    typed.current.text = ''
    setActive(selected >= 0 ? selected : last ? options.length - 1 : 0)
    setOpen(true)
  }
  useLayoutEffect(() => {
    if (!open) return
    const measure = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const viewport = window.visualViewport
      const vpW = viewport?.width ?? window.innerWidth
      const vpH = viewport?.height ?? window.innerHeight
      const offL = viewport?.offsetLeft ?? 0
      const offT = viewport?.offsetTop ?? 0
      const cardRect = typeof triggerRef.current?.closest === 'function'
        ? triggerRef.current.closest('.native-chat-composer-card, .quick-dispatch')?.getBoundingClientRect()
        : undefined
      const anchorTop = cardRect ? Math.min(rect.top, cardRect.top) : rect.top
      const anchorBottom = cardRect ? Math.max(rect.bottom, cardRect.bottom) : rect.bottom
      const width = Math.min(Math.max(rect.width, 212), 260, Math.max(120, vpW - 32))
      const placed = computeFloatingPosition({
        trigger: {
          left: rect.left - offL,
          right: rect.right - offL,
          width: rect.width,
          top: anchorTop - offT,
          bottom: anchorBottom - offT,
          height: anchorBottom - anchorTop,
        },
        floating: { width, height: Math.min(300, options.length * 36 + 16) },
        viewport: { width: vpW, height: vpH },
        placement: 'bottom-start',
        inset: 16,
        gap: 8,
      })
      const flip = placed.placement.startsWith('top')
      setPlacement({
        left: placed.left + offL,
        top: flip ? anchorTop - 8 : placed.top + offT,
        width,
        maxHeight: Math.max(120, placed.maxHeight),
        flip,
      })
    }
    const outside = (event: Event) => {
      const target = event.target as Node
      if (!rootRef.current?.contains(target) && !menuRef.current?.contains(target)) close(false)
    }
    measure()
    const stopScroll = listenOutsideScrollDismiss(menuRef.current, () => close(false), triggerRef.current)
    document.addEventListener('pointerdown', outside, true)
    window.addEventListener('resize', measure)
    window.visualViewport?.addEventListener('resize', measure)
    window.visualViewport?.addEventListener('scroll', measure)
    return () => {
      stopScroll()
      document.removeEventListener('pointerdown', outside, true)
      window.removeEventListener('resize', measure)
      window.visualViewport?.removeEventListener('resize', measure)
      window.visualViewport?.removeEventListener('scroll', measure)
    }
  }, [open, selected, canOpen, options.length])
  useEffect(() => {
    if (!open || active === null) return
    const option = menuRef.current?.querySelector<HTMLButtonElement>('[role="option"][data-index="' + active + '"]')
    option?.focus({ preventScroll: true })
    option?.scrollIntoView?.({ block: 'nearest' })
  }, [open, active])
  const onMenuKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    const index = active ?? current
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); return }
    if (event.key === 'Tab') { close(); return }
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive((index + 1) % options.length); return }
    if (event.key === 'ArrowUp') { event.preventDefault(); setActive((index + options.length - 1) % options.length); return }
    if (event.key === 'Home') { event.preventDefault(); setActive(0); return }
    if (event.key === 'End') { event.preventDefault(); setActive(options.length - 1); return }
    if (event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.altKey && !event.metaKey) {
      const now = Date.now()
      const text = (now - typed.current.at < 700 ? typed.current.text : '') + event.key.toLowerCase()
      typed.current = { at: now, text }
      const found = options.findIndex(level => (level === undefined ? '自动' : `p${level} ${names[level]}`).startsWith(text))
      if (found >= 0) setActive(found)
      event.preventDefault()
    }
  }
  const menu = open && placement ? <div ref={popup} id={id} className="priority-menu"
    onPointerMove={e=>highlightOption(e.currentTarget,e.target)} onFocus={e=>highlightOption(e.currentTarget,e.target)} data-flip={placement.flip ? 'true' : undefined} role="listbox" aria-label={label}
    onClick={event => event.stopPropagation()} onKeyDown={onMenuKey} style={{ position: 'fixed', left: placement.left, top: placement.top, width: placement.width, maxHeight: placement.maxHeight, transform: placement.flip ? 'translateY(-100%)' : undefined }}>
    {options.map((level, index) => <button key={level ?? 'auto'} type="button" role="option" data-index={index} tabIndex={-1}
      data-priority={level ?? 'auto'} aria-selected={index === current} onClick={() => choose(index)}>
      <PriorityIcon priority={level ?? 'auto'} /><span>{level === undefined ? '自动（由系统判断）' : `P${level} ${names[level]}`}</span>
      {index === current && <Check className="priority-menu__check" size={13} strokeWidth={1.85} aria-hidden="true" />}
    </button>)}
  </div> : null
  return <div ref={rootRef} className={classes} title={label + ' · ' + title} data-priority={value ?? 'auto'}
    data-busy={busy ? 'true' : undefined} data-disabled={disabled ? 'true' : undefined} data-kernel-pill={kernelPill}>
    <PriorityIcon priority={value ?? 'auto'} />
    <b aria-hidden="true">{value === undefined ? '自动' : 'P' + value}</b>
    {busy ? <Loader2 className="priority-field__spinner" size={12} aria-hidden="true" /> : <ChevronDown className="priority-field__chevron" size={12} aria-hidden="true" />}
    <button ref={triggerRef} type="button" className="priority-field__trigger" aria-label={label} aria-haspopup="listbox" aria-expanded={open}
      aria-controls={open ? id : undefined} disabled={disabled || busy} aria-busy={busy} onClick={() => open ? close() : show()}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing) return
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Enter' || event.key === ' ') {
          event.preventDefault(); show(event.key === 'ArrowUp')
        } else if (event.key === 'Escape' && open) { event.preventDefault(); event.stopPropagation(); close() }
      }} />
    <select aria-label={label} tabIndex={-1} aria-hidden="true" disabled={disabled || busy} aria-busy={busy} value={value ?? ''}
      onChange={event => {
        const selected = event.currentTarget.value
        const level = levels.find(p => String(p) === selected)
        if (level !== undefined || (automatic && selected === '')) onChange(level)
      }}>
      {automatic && <option value="">自动（由系统判断）</option>}
      {levels.map(p => <option key={p} value={p}>P{p} {names[p]}</option>)}
    </select>
    {menu && typeof document !== 'undefined' && document.body && import.meta.env.MODE !== 'test' ? createPortal(menu, document.body) : menu}
  </div>
}

export function TaskPriorityEditor({ desktop, item, connected, save }: {
  desktop?: boolean
  item: WorkItemDto
  connected: boolean
  save?: ConsoleDispatch['setTaskPriority']
}) {
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<TaskPriority>()
  const pending = useRef(false)
  const attempt = useRef<{ level: TaskPriority; id: string } | null>(null)
  const wrapRef = useRef<HTMLSpanElement>(null)
  if (isSessionGateCard(item.id)) return null
  const priority = levels.find(p => p === item.priority)
  if (priority === undefined) return null
  if (!save || !['queued', 'working', 'waiting'].includes(item.state)) {
    return <span className="priority-fixed" title={'优先级：' + names[priority]}>
      <PriorityIcon priority={priority} />
      {(desktop || priority < 2) && <span className="card__priority">{'P' + priority}</span>}
    </span>
  }

  async function change(level?: TaskPriority) {
    if (!save || level === undefined || level === priority || !connected || pending.current) return
    pending.current = true
    setBusy(true)
    setFailure(undefined)
    // Hold the last command ID across an ambiguous network failure. Never optimistically
    // move this card: the checked task response or a fresh SSE event drives its order.
    if (attempt.current?.level !== level) attempt.current = { level, id: uid('cmd') }
    try {
      await save(item, level, attempt.current.id)
      attempt.current = null
    } catch {
      setFailure(level)
      // Episode 017 · Optimistic update failure: 6px horizontal shake on the task card + inline retry
      triggerOptimisticShake(wrapRef.current?.closest<HTMLElement>('.card__underlay') ?? wrapRef.current)
    } finally {
      pending.current = false
      setBusy(false)
    }
  }
  return <span ref={wrapRef} className="contents">
    <PriorityPicker label={'调整优先级：' + item.goal} value={priority} onChange={change} disabled={!connected} busy={busy} />
    {failure !== undefined && failure !== priority && <span className="priority-failure" role="alert">保存失败，请重选</span>}
  </span>
}
