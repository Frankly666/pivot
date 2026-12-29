import { useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'
import { computeFloatingPosition, listenOutsideScrollDismiss } from './floatingCollision'
import { OverlayScrollbar } from './OverlayScrollbar'
import './craftSelect.css'

export interface CraftSelectOption {
  readonly value: string
  readonly label: string
  readonly group?: string
  readonly disabled?: boolean
}

/**
 * Shared dark/light custom dropdown replacing visible native `<select>` controls.
 * Portals inside the nearest `<dialog>` when mounted in a modal top layer so
 * menus never fall behind `showModal()` backdrops.
 */
export function CraftSelect({
  id,
  value,
  options,
  onChange,
  placeholder = '请选择…',
  disabled,
  busy,
  required,
  ariaLabel,
  className,
  size = 'md',
}: {
  readonly id?: string
  readonly value: string
  readonly options: readonly CraftSelectOption[]
  readonly onChange: (value: string) => void
  readonly placeholder?: string
  readonly disabled?: boolean
  readonly busy?: boolean
  readonly required?: boolean
  readonly ariaLabel?: string
  readonly className?: string
  readonly size?: 'sm' | 'md'
}) {
  const listId = useId()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [activeIdx, setActiveIdx] = useState(-1)
  const [pos, setPos] = useState<{ left: number; top: number; width: number; maxHeight: number; ox: string; oy: string } | null>(null)
  const [portalHost, setPortalHost] = useState<HTMLElement | null>(null)

  const selectable = useMemo(
    () => options.map((opt, idx) => ({ opt, idx })).filter((entry) => !entry.opt.disabled),
    [options],
  )
  const current = options.find((opt) => opt.value === value)
  const grouped = useMemo(() => {
    const sections: Array<{ group?: string; items: Array<{ opt: CraftSelectOption; idx: number }> }> = []
    options.forEach((opt, idx) => {
      const last = sections[sections.length - 1]
      if (last && last.group === opt.group) last.items.push({ opt, idx })
      else sections.push({ group: opt.group, items: [{ opt, idx }] })
    })
    return sections
  }, [options])

  const close = (restoreFocus = true) => {
    setOpen(false)
    if (restoreFocus) triggerRef.current?.focus({ preventScroll: true })
  }

  const pick = (next: CraftSelectOption) => {
    if (next.disabled) return
    onChange(next.value)
    close(true)
  }

  useLayoutEffect(() => {
    if (!open) return
    const trigger = triggerRef.current
    setPortalHost(trigger?.closest('dialog') ?? (typeof document !== 'undefined' ? document.body : null))
    const measure = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const width = Math.min(Math.max(rect.width, 136), 340, window.innerWidth - 32)
      const estHeight = Math.min(320, Math.max(88, options.length * 34 + 16))
      const placed = computeFloatingPosition({
        trigger: rect,
        floating: { width, height: estHeight },
        viewport: { width: window.innerWidth, height: window.innerHeight },
        placement: 'bottom-start',
        inset: 12,
        gap: 6,
      })
      setPos({
        left: placed.left,
        top: placed.top,
        width,
        maxHeight: Math.max(120, Math.min(360, placed.maxHeight)),
        ox: placed.originX,
        oy: placed.originY,
      })
    }
    measure()
    const onPointer = (event: Event) => {
      const target = event.target as Node
      if (!triggerRef.current?.contains(target) && !panelRef.current?.contains(target)) {
        close(false)
      }
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        close(true)
      } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        if (!selectable.length) return
        event.preventDefault()
        const curPos = selectable.findIndex((entry) => entry.idx === activeIdx)
        const step = event.key === 'ArrowDown' ? 1 : -1
        const next = curPos < 0 ? 0 : (curPos + step + selectable.length) % selectable.length
        setActiveIdx(selectable[next].idx)
      } else if (event.key === 'Enter' && activeIdx >= 0 && options[activeIdx]) {
        event.preventDefault()
        pick(options[activeIdx])
      }
    }
    const stopScroll = listenOutsideScrollDismiss(panelRef.current, () => close(false), triggerRef.current)
    document.addEventListener('pointerdown', onPointer, true)
    document.addEventListener('keydown', onKey, true)
    window.addEventListener('resize', measure)
    return () => {
      stopScroll()
      document.removeEventListener('pointerdown', onPointer, true)
      document.removeEventListener('keydown', onKey, true)
      window.removeEventListener('resize', measure)
    }
  }, [open, activeIdx, options, selectable])

  const openMenu = () => {
    if (disabled || busy || !options.length) return
    const selectedIdx = options.findIndex((opt) => opt.value === value && !opt.disabled)
    setActiveIdx(selectedIdx >= 0 ? selectedIdx : (selectable[0]?.idx ?? -1))
    setOpen((prev) => !prev)
  }

  const display = current ? current.label : placeholder
  const popover = open && pos ? (
    <div
      ref={panelRef}
      id={listId}
      className="csel-popover"
      role="listbox"
      aria-label={ariaLabel}
      style={{ left: pos.left, top: pos.top, width: pos.width, maxHeight: pos.maxHeight, '--csel-ox': pos.ox, '--csel-oy': pos.oy } as CSSProperties}
    >
      <div className="csel-scroll-host">
        <div ref={scrollRef} className="csel-list">
          {grouped.map((section, gIdx) => (
            <div key={section.group ?? `g-${gIdx}`} className="csel-group">
              {section.group && <p className="csel-group__title">{section.group}</p>}
              {section.items.map(({ opt, idx }) => {
                const selected = opt.value === value
                return (
                  <button
                    key={`${opt.group ?? ''}:${opt.value}:${idx}`}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    disabled={opt.disabled}
                    data-active={idx === activeIdx ? 'true' : undefined}
                    className="csel-option"
                    onPointerEnter={() => setActiveIdx(idx)}
                    onClick={() => pick(opt)}
                  >
                    <span className="csel-option__label">{opt.label}</span>
                    {selected && <Check size={13} className="csel-option__check" aria-hidden="true" />}
                  </button>
                )
              })}
            </div>
          ))}
        </div>
        <OverlayScrollbar scrollRef={scrollRef} menuMode />
      </div>
    </div>
  ) : null

  return (
    <div className={`csel-wrap csel-wrap--${size}${className ? ` ${className}` : ''}`} data-craft-select="">
      <button
        ref={triggerRef}
        type="button"
        className="csel-trigger"
        disabled={disabled || busy || !options.length}
        aria-label={ariaLabel}
        aria-busy={busy || undefined}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={openMenu}
      >
        <span className={`csel-trigger__label${current ? '' : ' is-placeholder'}`}>{display}</span>
        <ChevronDown size={13} className="csel-trigger__chevron" aria-hidden="true" />
      </button>
      {(required || id) && (
        <select
          id={id}
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          required={required}
          disabled={disabled}
          value={value}
          onChange={(e) => onChange(e.currentTarget.value)}
        >
          <option value="">{placeholder}</option>
          {options.map((opt) => (
            <option key={`${opt.group ?? ''}:${opt.value}`} value={opt.value} disabled={opt.disabled}>{opt.label}</option>
          ))}
        </select>
      )}
      {popover && portalHost && import.meta.env.MODE !== 'test'
        ? createPortal(popover, portalHost)
        : popover}
    </div>
  )
}
