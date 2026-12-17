/* SA-45 · Multica SegmentedToggle recipe.
 * Provenance: /workspace/multica/packages/views/common/segmented-toggle.tsx
 * CSS visual tokens live in settings-multica.css (.mc-segmented-*).
 */
import { useId, useRef, type ReactNode } from 'react'
import { motion } from 'motion/react'
import { useReduceMotion } from '../mission/boardMotion'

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
  const indicatorId = useId()
  const prefersReducedMotion = useReduceMotion()
  const transition = prefersReducedMotion
    ? { duration: 0 }
    : { type: 'spring' as const, stiffness: 500, damping: 38, mass: 0.6 }

  return (
    <div ref={group} className="mc-segmented" role="radiogroup" aria-label={ariaLabel}>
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
            {active ? (
              <motion.span
                layoutId={indicatorId}
                transition={transition}
                aria-hidden="true"
                data-slot="segmented-toggle-indicator"
                className="mc-segmented__indicator"
              />
            ) : null}
            <span className="mc-segmented__label">{label}</span>
          </button>
        )
      })}
    </div>
  )
}
