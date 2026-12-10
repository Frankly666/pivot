export function paletteColor(color?: string | null): string | undefined {
  return color ?? undefined
}
export function paletteSlot(_color?: string | null): string | null {
  return null
}
export function useReducedMotion(): boolean {
  if (typeof window === 'undefined') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** Upstream `prefersReducedMotion()` read once, for code outside render
 *  (packages/core/appearance/index.ts:392). The Appearance switch has no Pivot
 *  store, so only the system preference is read. */
export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined') return false
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true
}
