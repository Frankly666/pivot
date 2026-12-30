import MagpieMono from '../../vendor/lobe-icons/Magpie-Mono.mjs'

export interface MagpieMarkProps {
  size?: number
  className?: string
  strokeWidth?: number
}

export function MagpieMark({ size = 16, className }: MagpieMarkProps) {
  return <MagpieMono size={size} className={className} aria-hidden="true" />
}

export default MagpieMark
