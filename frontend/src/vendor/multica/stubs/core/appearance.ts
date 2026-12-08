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
