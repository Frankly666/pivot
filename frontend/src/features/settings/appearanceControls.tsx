/* SA-45 · Multica appearance controls (select.tsx + slider.tsx recipes as plain DOM).
 * Provenance:
 *   /workspace/multica/packages/ui/components/ui/select.tsx  → data-slot select-*
 *   /workspace/multica/packages/ui/components/ui/slider.tsx  → data-slot slider-*
 *   /workspace/multica/packages/views/settings/components/appearance-tab.tsx
 *     LatinFontSelect / CjkFontSelect / FontSizeSlider (rows, option order, labels)
 * Pivot has no @base-ui / Tailwind, so the wrappers emit the donor's `data-slot`
 * contract and the copied recipes live in ../../styles/settings-appearance-controls.css.
 * Controlled: persistence is the responsibility of the caller.
 */
import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'

/** Vitest fake DOM cannot host createPortal well; live browser portals to body so .mc-settings-card overflow:hidden does not clip the menu. */
const PORTAL_TO_BODY = import.meta.env.MODE !== 'test'

/* select.tsx SelectContent: sideOffset 4, align end, w-(--anchor-width) min-w-36. */
const SIDE_OFFSET = 4
const MIN_MENU_WIDTH = 144
const MENU_VIEWPORT_GAP = 8

/** Menus are portalled out of the card. Fit the visible area, including when
 * the keyboard is up, and flip above a trigger near the bottom edge. */
export function fitAppearanceMenu(
  rect: Pick<DOMRect, 'top' | 'bottom' | 'right' | 'width'>,
  minWidth: number,
  viewport: Pick<VisualViewport, 'offsetLeft' | 'offsetTop' | 'width' | 'height'>,
) {
  const gap = MENU_VIEWPORT_GAP
  const x = viewport.offsetLeft + gap
  const y = viewport.offsetTop + gap
  const right = viewport.offsetLeft + viewport.width - gap
  const bottom = viewport.offsetTop + viewport.height - gap
  const width = Math.max(0, Math.min(Math.max(rect.width, minWidth), right - x))
  const left = Math.max(x, Math.min(rect.right - width, right - width))
  const above = Math.min(rect.top - SIDE_OFFSET, bottom) - y
  const below = bottom - Math.max(rect.bottom + SIDE_OFFSET, y)
  const flip = below < 256 && above > below
  return {
    left, width,
    top: flip ? Math.min(rect.top - SIDE_OFFSET, bottom) : Math.max(rect.bottom + SIDE_OFFSET, y),
    maxHeight: Math.max(0, flip ? above : below),
    transform: flip ? 'translateY(-100%)' : undefined,
  }
}

export interface AppearanceOption {
  readonly value: string
  readonly label: string
  /** CSS font-family the option is drawn in (donor `style={{ fontFamily }}`). */
  readonly family?: string
  readonly icon?: ReactNode
  /** Right-hand caption: ui_font[id] / code_font[id] hint, or the CJK sample. */
  readonly hint?: string
  /** select.tsx SelectGroup + SelectLabel heading. */
  readonly group?: string
}

/** A controlled picker. The focused option is a preview: arrows and Escape
 * never write a setting. An action menu has the same placement, no selection. */
export function AppearanceSelect({
  value, options, onChange, ariaLabel, listLabel, disabled, busy, placeholder,
  minMenuWidth = MIN_MENU_WIDTH, actionMenu = false, className, describedBy,
}: {
  readonly value: string
  readonly options: readonly AppearanceOption[]
  readonly onChange: (value: string) => void
  readonly ariaLabel: string
  readonly listLabel?: string
  readonly minMenuWidth?: number
  readonly disabled?: boolean
  readonly busy?: boolean
  readonly placeholder?: string
  readonly actionMenu?: boolean
  readonly className?: string
  readonly describedBy?: string
}) {
  const id = useId()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const [active, setActive] = useState<number | null>(null)
  const [place, setPlace] = useState<ReturnType<typeof fitAppearanceMenu> | null>(null)
  const selected = options.findIndex((option) => option.value === value)
  const current = options[selected]
  const open = active !== null && !busy && !disabled && options.length > 0
  const focusIndex = Math.min(active ?? 0, options.length - 1)
  const typed = useRef({ time: 0, text: '' })
  const close = () => {
    setActive(null)
    triggerRef.current?.focus({ preventScroll: true })
  }
  const choose = (option: AppearanceOption) => {
    close()
    if (option.value !== value || actionMenu) onChange(option.value)
  }
  const show = (last = false) => {
    if (!options.length || disabled || busy) return
    typed.current.text = ''
    setActive(selected >= 0 ? selected : last ? options.length - 1 : 0)
  }

  useLayoutEffect(() => {
    if (!open) {
      setActive(null)
      setPlace(null)
      return
    }
    const measure = (event?: Event) => {
      if (event?.target instanceof Node && menuRef.current?.contains(event.target)) return
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const viewport = window.visualViewport ?? {
        offsetTop: 0, offsetLeft: 0, width: window.innerWidth, height: window.innerHeight,
      }
      if (rect.bottom < viewport.offsetTop || rect.top > viewport.offsetTop + viewport.height) {
        setActive(null)
        return
      }
      setPlace(fitAppearanceMenu(rect, minMenuWidth, viewport))
    }
    const dismiss = (event: Event) => {
      const target = event.target as Node
      if (!triggerRef.current?.contains(target) && !menuRef.current?.contains(target)) setActive(null)
    }
    measure()
    document.addEventListener('pointerdown', dismiss, true)
    document.addEventListener('focusin', dismiss)
    window.visualViewport?.addEventListener('resize', measure)
    window.visualViewport?.addEventListener('scroll', measure)
    window.addEventListener('scroll', measure, true)
    window.addEventListener('resize', measure)
    return () => {
      document.removeEventListener('pointerdown', dismiss, true)
      document.removeEventListener('focusin', dismiss)
      window.visualViewport?.removeEventListener('resize', measure)
      window.visualViewport?.removeEventListener('scroll', measure)
      window.removeEventListener('scroll', measure, true)
      window.removeEventListener('resize', measure)
    }
  }, [open, minMenuWidth])

  useLayoutEffect(() => {
    if (!open || !place) return
    const option = menuRef.current?.querySelectorAll<HTMLButtonElement>('[data-slot="select-item"]')[focusIndex]
    option?.focus({ preventScroll: true })
    option?.scrollIntoView?.({ block: 'nearest' })
  }, [open, place, focusIndex])

  const onMenuKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    const n = options.length
    if (event.key === 'Tab') {
      // Move focus back to the anchor before the browser computes tab order.
      close()
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      close()
      return
    }
    if (event.key === 'ArrowDown') setActive((focusIndex + 1) % n)
    else if (event.key === 'ArrowUp') setActive((focusIndex + n - 1) % n)
    else if (event.key === 'Home') setActive(0)
    else if (event.key === 'End') setActive(n - 1)
    else if (event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.altKey && !event.metaKey) {
      const now = Date.now()
      const prefix = (now - typed.current.time < 700 ? typed.current.text : '') + event.key.toLowerCase()
      typed.current = { time: now, text: prefix }
      const index = options.findIndex(({ label, value }) => [label, value].some(text => text.toLowerCase().startsWith(prefix)))
      if (index >= 0) setActive(index)
    } else return // Native buttons activate on Enter and Space.
    event.preventDefault()
  }

  const menu = open && place ? (
    <div ref={menuRef} id={id} className="appearance-options" data-slot="select-content"
      role={actionMenu ? 'menu' : 'listbox'} aria-label={listLabel ?? ariaLabel}
      onKeyDown={onMenuKey} style={{ position: 'fixed', ...place, maxHeight: Math.min(370, place.maxHeight) }}>
      <div data-slot="select-list">
        {options.map((option, index) => (
          <div key={option.value} data-slot="select-group" role="presentation">
            {option.group && options[index - 1]?.group !== option.group
              ? <div data-slot="select-label" aria-hidden="true">{option.group}</div> : null}
            <button type="button" role={actionMenu ? 'menuitem' : 'option'} tabIndex={-1}
              aria-selected={actionMenu ? undefined : index === selected}
              data-slot="select-item" onClick={() => choose(option)}>
              <span data-slot="select-item-text" style={{ fontFamily: option.family }}>
                {option.icon}
                <span>{option.label}</span>
                {option.hint ? <span className="select-hint">{option.hint}</span> : null}
              </span>
              {!actionMenu && <span data-slot="select-item-indicator" aria-hidden="true">
                {index === selected ? <Check size={16} /> : null}
              </span>}
            </button>
          </div>
        ))}
      </div>
    </div>
  ) : null

  return (
    <>
      <button ref={triggerRef} type="button" data-slot="select-trigger" data-size="sm"
        className={className ?? 'p2-select-trigger'} aria-haspopup={actionMenu ? 'menu' : 'listbox'}
        aria-expanded={open} aria-controls={open ? id : undefined}
        aria-label={current?.label ? `${ariaLabel}，${current.label}` : ariaLabel} aria-describedby={describedBy}
        title={current?.label ?? placeholder}
        aria-disabled={busy || undefined} aria-busy={busy || undefined}
        disabled={disabled || !options.length}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault()
            show(event.key === 'ArrowUp')
          }
        }}
        onClick={() => open ? close() : show()}>
        <span data-slot="select-value">
          {current?.icon}
          <span style={{ fontFamily: current?.family }}>{current?.label ?? placeholder ?? ariaLabel}</span>
        </span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      {menu && PORTAL_TO_BODY && typeof document !== 'undefined' && document.body
        ? createPortal(menu, document.body)
        : menu}
    </>
  )
}

/** appearance-tab.tsx FontSizeSlider: small A · Slider · large A · value caption. */
export function AppearanceSlider({
  label,
  sizes,
  value,
  isDefault,
  onChange,
}: {
  readonly label: string
  readonly sizes: readonly number[]
  readonly value: number
  readonly isDefault: boolean
  readonly onChange: (size: number) => void
}) {
  const controlRef = useRef<HTMLDivElement>(null)
  const min = sizes[0] ?? 0
  const max = sizes[sizes.length - 1] ?? 0
  const ratio = max > min ? (value - min) / (max - min) : 0

  const nearest = (raw: number) =>
    sizes.reduce((best, size) => (Math.abs(size - raw) < Math.abs(best - raw) ? size : best), sizes[0] ?? min)

  const setFromClientX = (clientX: number) => {
    const rect = controlRef.current?.getBoundingClientRect()
    if (!rect || rect.width === 0) return
    const clamped = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width))
    const next = nearest(min + clamped * (max - min))
    if (next !== value) onChange(next)
  }

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId)
    setFromClientX(event.clientX)
  }
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) setFromClientX(event.clientX)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const index = sizes.indexOf(value)
    let next = index
    if (event.key === 'ArrowRight' || event.key === 'ArrowUp') next = Math.min(sizes.length - 1, index + 1)
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowDown') next = Math.max(0, index - 1)
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = sizes.length - 1
    else return
    event.preventDefault()
    const size = sizes[next]
    if (size !== undefined && size !== value) onChange(size)
  }

  return (
    <div className="p2-slider">
      <span aria-hidden="true" className="p2-slider__end p2-slider__end--small">A</span>
      <div data-slot="slider" className="p2-slider__track-wrap">
        <div
          ref={controlRef}
          data-slot="slider-control"
          className="p2-slider__control"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
        >
          <div data-slot="slider-track" className="p2-slider__track">
            <div data-slot="slider-range" className="p2-slider__range" style={{ width: `${ratio * 100}%` }} />
          </div>
          <div
            data-slot="slider-thumb"
            className="p2-slider__thumb"
            role="slider"
            tabIndex={0}
            aria-label={label}
            aria-valuemin={min}
            aria-valuemax={max}
            aria-valuenow={value}
            aria-valuetext={isDefault ? `${value} px · 默认` : `${value} px`}
            onKeyDown={onKeyDown}
            style={{ left: `calc(${ratio} * (100% - 12px))` }}
          />
        </div>
      </div>
      <span aria-hidden="true" className="p2-slider__end p2-slider__end--large">A</span>
      <span className="p2-slider__value">
        {isDefault ? `${value} px · 默认` : `${value} px`}
      </span>
    </div>
  )
}
