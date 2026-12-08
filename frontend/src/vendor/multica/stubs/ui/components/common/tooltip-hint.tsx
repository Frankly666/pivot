import type { ReactNode } from 'react'
export function TooltipHint({ label, children }: { label: string; side?: string; children: ReactNode }) {
  return <span title={label}>{children}</span>
}
