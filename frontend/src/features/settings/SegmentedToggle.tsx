/* SA-45 · Multica SegmentedToggle recipe.
 * Provenance: /workspace/multica/packages/views/common/segmented-toggle.tsx
 * CSS visual tokens live in settings-multica.css (.mc-segmented-*).
 */
import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { useReduceMotion } from '../mission/boardMotion'
import { animatePillStretch } from '../../ui/glidingPill'

export function SegmentedToggle<T extends string>({
  value,
  options,
  onChange,
  buttonClassName,
  ariaLabel,
}: {
  readonly value: T
  readonly options: ReadonlyArray<readonly [T, ReactNode]>
  readonly onChange: (value: T) => void
  readonly buttonClassName?: string
  readonly ariaLabel: string
}) {
  const group = useRef<HTMLDivElement>(null)
  const pillRef = useRef<HTMLSpanElement>(null)
  const prefersReducedMotion = useReduceMotion()
  const [indicator, setIndicator] = useState<{ x: number; width: number } | null>(null)
  const prevBox = useRef<{ x: number; width: number } | null>(null)

  useLayoutEffect(() => {
    const host = group.current
    if (!host) return
    let frame = 0
    const measure = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const active = host.querySelector<HTMLButtonElement>('[aria-checked="true"]')
        if (!active) return
        const nextX = active.offsetLeft
        const nextWidth = active.offsetWidth
        const prev = prevBox.current
        prevBox.current = { x: nextX, width: nextWidth }
        setIndicator({ x: nextX, width: nextWidth })
        if (prev && Math.abs(prev.x - nextX) > 2 && !prefersReducedMotion) {
          animatePillStretch(
            pillRef.current,
            { x: prev.x, y: 0, w: prev.width, h: active.offsetHeight },
            { x: nextX, y: 0, w: nextWidth, h: active.offsetHeight },
            true,
          )
        }
      })
    }
    measure()
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    observer?.observe(host)
    return () => {
      cancelAnimationFrame(frame)
      observer?.disconnect()
    }
  }, [value, options.length, prefersReducedMotion])

  const indicatorStyle = indicator
    ? ({ '--indicator-x': `${indicator.x}px`, '--indicator-width': `${indicator.width}px` } as CSSProperties)
    : undefined

  return (
    <div ref={group} className="mc-segmented" role="radiogroup" aria-label={ariaLabel}>
      <span
        ref={pillRef}
        aria-hidden="true"
        data-slot="segmented-toggle-indicator"
        data-instant={prefersReducedMotion ? 'true' : undefined}
        className="mc-segmented__indicator"
        style={indicatorStyle}
      />
      {options.map(([key, label], index) => {
        const active = value === key
        return (
          <button
            key={key}
            type="button"
            role="radio"
            aria-checked={active}
            tabIndex={active ? 0 : -1}
            onKeyDown={(event) => {
              const count = options.length
              let next: number
              switch (event.key) {
                case 'ArrowLeft': case 'ArrowUp': next = (index + count - 1) % count; break
                case 'ArrowRight': case 'ArrowDown': next = (index + 1) % count; break
                case 'Home': next = 0; break
                case 'End': next = count - 1; break
                default: return
              }
              event.preventDefault()
              group.current?.querySelectorAll<HTMLButtonElement>('[role="radio"]')[next]?.focus()
              if (options[next][0] !== value) onChange(options[next][0])
            }}
            onClick={() => {
              if (key !== value) onChange(key)
            }}
            className={['mc-segmented__btn', buttonClassName, active ? 'is-active' : ''].filter(Boolean).join(' ')}
          >
            <span className="mc-segmented__label">{label}</span>
          </button>
        )
      })}
    </div>
  )
}
