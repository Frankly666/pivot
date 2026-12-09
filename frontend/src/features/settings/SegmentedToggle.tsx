/* SA-45 · Multica SegmentedToggle recipe.
 * Provenance: /workspace/multica/packages/views/common/segmented-toggle.tsx
 * CSS visual tokens live in settings-multica.css (.mc-segmented-*).
 */
import { useId, type ReactNode } from 'react'
import { motion, useReducedMotion } from 'motion/react'

export function SegmentedToggle<T extends string>({
  value,
  options,
  onChange,
  buttonClassName,
}: {
  readonly value: T
  readonly options: ReadonlyArray<readonly [T, ReactNode]>
  readonly onChange: (value: T) => void
  readonly buttonClassName?: string
}) {
  const indicatorId = useId()
  const prefersReducedMotion = useReducedMotion()
  const transition = prefersReducedMotion
    ? { duration: 0 }
    : { type: 'spring' as const, stiffness: 500, damping: 38, mass: 0.6 }

  return (
    <div className="mc-segmented" role="presentation">
      {options.map(([key, label]) => {
        const active = value === key
        return (
          <button
            key={key}
            type="button"
            aria-pressed={active}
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
