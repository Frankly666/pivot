import type { ComponentType } from 'react'
import './modeBadgeIcon.css'

export type ModeBadgeSize = 'sm' | 'md' | 'lg'

type GlyphIcon = ComponentType<{
  readonly size?: number
  readonly strokeWidth?: number
  readonly className?: string
  readonly 'aria-hidden'?: boolean
}>

const ICON_PX: Record<ModeBadgeSize, number> = {
  sm: 14,
  md: 14,
  lg: 15,
}

export function ModeBadgeIcon({
  icon: Icon,
  size = 'md',
  active = false,
  className,
}: {
  readonly icon: GlyphIcon
  readonly size?: ModeBadgeSize
  readonly active?: boolean
  readonly className?: string
}) {
  return (
    <span
      className={className ? `p2-mode-badge ${className}` : 'p2-mode-badge'}
      data-size={size}
      data-active={active ? 'true' : undefined}
      aria-hidden="true"
    >
      <Icon size={ICON_PX[size]} strokeWidth={size === 'sm' ? 1.75 : 1.65} aria-hidden />
    </span>
  )
}
