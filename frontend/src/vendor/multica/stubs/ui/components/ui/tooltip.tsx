import type { ReactNode } from 'react'

export function Tooltip({ children }: { children: ReactNode }) { return <>{children}</> }
export function TooltipTrigger({ children, render, asChild: _a, ...props }: { children?: ReactNode; render?: ReactNode; asChild?: boolean; [k: string]: unknown }) {
  return <>{render ?? <span {...props}>{children}</span>}</>
}
export function TooltipContent({ children }: { children?: ReactNode; side?: string }) {
  return <span className="sr-only">{children}</span>
}
