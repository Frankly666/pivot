import type { ComponentType } from 'react'
import './modeBadgeIcon.css'

export type ModeBadgeTone = 'cobalt' | 'amber' | 'emerald' | 'iris'
export type ModeBadgeSize = 'sm' | 'md' | 'lg'

type GlyphIcon = ComponentType<{
  readonly size?: number
  readonly strokeWidth?: number
  readonly className?: string
  readonly 'aria-hidden'?: boolean
}>

const ICON_PX: Record<ModeBadgeSize, number> = {
  sm: 10.5,
  md: 13.5,
  lg: 15.5,
}

export function ModeBadgeIcon({
  icon: Icon,
  tone,
  size = 'md',
  className,
}: {
  readonly icon: GlyphIcon
  readonly tone: ModeBadgeTone
  readonly size?: ModeBadgeSize
  readonly className?: string
}) {
  return (
    <span
      className={className ? `p2-mode-badge ${className}` : 'p2-mode-badge'}
      data-mode-badge={tone}
      data-size={size}
      aria-hidden="true"
    >
      <Icon size={ICON_PX[size]} strokeWidth={2.15} aria-hidden />
    </span>
  )
}
