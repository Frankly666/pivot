import { useRef, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
/* select.tsx SelectContent: sideOffset 4, align end, w-(--anchor-width) min-w-36. */
export const SIDE_OFFSET = 4
export const MIN_MENU_WIDTH = 144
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
  /** Extra text matched by the built-in search box. */
  readonly searchText?: string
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
  /** Extra text matched by the built-in search box. */
  readonly searchText?: string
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

  const dragRectRef = useRef<DOMRect | null>(null)
  const setFromClientX = (clientX: number, rect?: DOMRect | null) => {
    const box = rect ?? controlRef.current?.getBoundingClientRect()
    if (!box || box.width === 0) return
    const clamped = Math.min(1, Math.max(0, (clientX - box.left) / box.width))
    const next = nearest(min + clamped * (max - min))
    if (next !== value) onChange(next)
  }
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId)
    dragRectRef.current = controlRef.current?.getBoundingClientRect() ?? null
    setFromClientX(event.clientX, dragRectRef.current)
  }
  const clearDrag = () => { dragRectRef.current = null }
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => { if (event.currentTarget.hasPointerCapture(event.pointerId)) setFromClientX(event.clientX, dragRectRef.current) }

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
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={clearDrag} onPointerCancel={clearDrag}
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
