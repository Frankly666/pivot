/* Verbatim-shape stand-in for packages/ui/components/common/shimmer-text.tsx.
 * The donor's class strings are preserved; the shimmer animation is supplied
 * by Multica's own utility CSS (vendored, not authored). */
import { cn } from './cn'
import type { ReactNode } from 'react'

export function ShimmerText({ active, className, children }: { readonly active?: boolean; readonly className?: string; readonly children: ReactNode }) {
  return <span className={cn(className, active && 'shimmer-text')}>{children}</span>
}
