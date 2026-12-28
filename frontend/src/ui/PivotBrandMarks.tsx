import type { SVGProps } from 'react'

/** The single Pivot mark: closed, mathematically symmetric lemniscate loop centered on (12, 12). */
const LOOP_PATH = 'M12 12C9.2 7.6 3.5 7.6 3.5 12C3.5 16.4 9.2 16.4 12 12C14.8 7.6 20.5 7.6 20.5 12C20.5 16.4 14.8 16.4 12 12Z'

export function PivotBrandMark({ className }: { readonly className?: string }) {
  return (
    <svg className={className} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <rect x="0.5" y="0.5" width="31" height="31" rx="8" fill="var(--p2-brand-start)" />
      <rect x="0.75" y="0.75" width="30.5" height="30.5" rx="7.75" stroke="var(--p2-brand-ink)" strokeOpacity=".18" strokeWidth="1.5" />
      <path d={LOOP_PATH} transform="translate(2.2 2.2) scale(1.15)" stroke="var(--p2-brand-ink)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

interface SuperAgentMarkProps extends Omit<SVGProps<SVGSVGElement>, 'width' | 'height'> {
  readonly size?: number
  readonly strokeWidth?: number
}

/** Loop-only form for compact model and Super Agent controls. */
export function SuperAgentMark({ size = 16, strokeWidth = 2.0, ...props }: SuperAgentMarkProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" {...props}>
      <path d={LOOP_PATH} stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}
