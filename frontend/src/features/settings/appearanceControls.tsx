/* SA-45 · Multica appearance controls (select.tsx + slider.tsx recipes as plain DOM).
 * Provenance:
 *   /workspace/multica/packages/ui/components/ui/select.tsx  → data-slot select-*
 *   /workspace/multica/packages/ui/components/ui/slider.tsx  → data-slot slider-*
 *   /workspace/multica/packages/views/settings/components/appearance-tab.tsx
 *     LatinFontSelect / CjkFontSelect / FontSizeSlider (rows, option order, labels)
 * Pivot has no @base-ui / Tailwind, so the wrappers emit the donor's `data-slot`
 * contract and the copied recipes live in ../../styles/settings-appearance-controls.css.
 * Display only: every control is driven by the caller's local React state.
 */
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'

/** Vitest fake DOM cannot host createPortal well; live browser portals to body so .mc-settings-card overflow:hidden does not clip the menu. */
const PORTAL_TO_BODY = import.meta.env.MODE !== 'test'

/* select.tsx SelectContent: sideOffset 4, align end, w-(--anchor-width) min-w-36. */
const SIDE_OFFSET = 4
const MIN_MENU_WIDTH = 144
const MENU_VIEWPORT_GAP = 8

export interface AppearanceOption {
  readonly value: string
  readonly label: string
  /** CSS font-family the option is drawn in (donor `style={{ fontFamily }}`). */
  readonly family?: string
  /** Right-hand caption: ui_font[id] / code_font[id] hint, or the CJK sample. */
  readonly hint?: string
  /** select.tsx SelectGroup + SelectLabel heading. */
  readonly group?: string
}

function useDismiss(open: boolean, onClose: () => void, inside: readonly React.RefObject<HTMLElement | null>[]) {
  useEffect(() => {
    if (!open) return
    const onDoc = (event: MouseEvent) => {
      const target = event.target as Node
      if (inside.some((ref) => ref.current?.contains(target))) return
      onClose()
    }
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, onClose, inside])
}

export function AppearanceSelect({
  value,
  options,
  onChange,
  ariaLabel,
  minMenuWidth = MIN_MENU_WIDTH,
}: {
  readonly value: string
  readonly options: readonly AppearanceOption[]
  readonly onChange: (value: string) => void
  readonly ariaLabel: string
  /** select.tsx SelectContent className `min-w-80` on the CJK menu. */
  readonly minMenuWidth?: number
}) {
  const [open, setOpen] = useState(false)
  const [place, setPlace] = useState<{ top: number; left: number; width: number; maxHeight: number } | null>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const current = options.find((option) => option.value === value) ?? options[0]

  useDismiss(open, () => setOpen(false), [triggerRef, menuRef])

  useLayoutEffect(() => {
    if (!open) return
    const measure = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const width = Math.max(rect.width, minMenuWidth)
      const top = rect.bottom + SIDE_OFFSET
      setPlace({
        top,
        left: Math.max(MENU_VIEWPORT_GAP, rect.right - width),
        width,
        maxHeight: Math.max(160, window.innerHeight - top - MENU_VIEWPORT_GAP),
      })
    }
    measure()
    window.addEventListener('scroll', measure, true)
    window.addEventListener('resize', measure)
    return () => {
      window.removeEventListener('scroll', measure, true)
      window.removeEventListener('resize', measure)
    }
  }, [open, minMenuWidth])

  const menu = open && place ? (
    <div
      ref={menuRef}
      data-slot="select-content"
      role="listbox"
      aria-label={ariaLabel}
      style={{ position: 'fixed', top: place.top, left: place.left, width: place.width, maxHeight: place.maxHeight }}
    >
      <div data-slot="select-list">
        {options.map((option, index) => {
          const active = option.value === value
          const groupStart = option.group && options[index - 1]?.group !== option.group
          return (
            <div key={option.value} data-slot="select-group" role="group" aria-label={option.group}>
              {groupStart ? <div data-slot="select-label">{option.group}</div> : null}
              <button
                type="button"
                role="option"
                aria-selected={active}
                data-slot="select-item"
                onClick={() => {
                  onChange(option.value)
                  setOpen(false)
                }}
              >
                <span data-slot="select-item-text">
                  <span className="flex min-w-0 flex-1 items-baseline justify-between gap-4">
                    <span className="truncate" style={{ fontFamily: option.family }}>{option.label}</span>
                    {option.hint ? (
                      <span className="shrink-0 text-caption text-muted-foreground" style={{ fontFamily: option.family }}>
                        {option.hint}
                      </span>
                    ) : null}
                  </span>
                </span>
                <span data-slot="select-item-indicator" aria-hidden="true">
                  {active ? <Check size={14} /> : null}
                </span>
              </button>
            </div>
          )
        })}
      </div>
    </div>
  ) : null

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        data-slot="select-trigger"
        data-size="sm"
        className="w-48"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        onClick={() => setOpen((v) => !v)}
      >
        <span data-slot="select-value">
          <span style={{ fontFamily: current?.family }}>{current?.label}</span>
        </span>
        <ChevronDown size={16} aria-hidden="true" className="pointer-events-none shrink-0 text-muted-foreground" />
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
    <div className="mc-appearance-slider-row flex w-56 items-center gap-3">
      <span aria-hidden="true" className="text-caption text-muted-foreground">
        A
      </span>
      <div data-slot="slider" className="flex-1">
        <div
          ref={controlRef}
          data-slot="slider-control"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
        >
          <div data-slot="slider-track">
            <div data-slot="slider-range" style={{ width: `${ratio * 100}%` }} />
          </div>
          <div
            data-slot="slider-thumb"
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
      <span aria-hidden="true" className="text-title-sm text-muted-foreground">
        A
      </span>
      <span className="mc-appearance-slider-value min-w-24 shrink-0 whitespace-nowrap text-right text-caption tabular-nums text-muted-foreground">
        {isDefault ? `${value} px · 默认` : `${value} px`}
      </span>
    </div>
  )
}
