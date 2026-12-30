import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Episode 023 · Mobile bottom tab bar auto-collapse on downward scroll.
 * Collapses into a compact centered capsule after scrolling down > 48px,
 * and expands on upward scroll (> 16px), near top, or explicit tap.
 */
export function useMobileTabCollapse(enabled: boolean) {
  const [collapsed, setCollapsed] = useState(false)
  const lastY = useRef(0)
  const anchorY = useRef(0)

  const expand = useCallback(() => {
    setCollapsed(false)
    anchorY.current = lastY.current
  }, [])

  useEffect(() => {
    if (!enabled || typeof window === 'undefined') {
      setCollapsed(false)
      return
    }
    const readScrollY = (target: EventTarget | null) => {
      if (target instanceof HTMLElement && target.scrollHeight > target.clientHeight + 24) {
        return target.scrollTop
      }
      return window.scrollY || document.documentElement.scrollTop || 0
    }
    const onScroll = (event: Event) => {
      const y = Math.max(0, readScrollY(event.target))
      const delta = y - lastY.current
      lastY.current = y
      if (y <= 24) {
        setCollapsed(false)
        anchorY.current = y
        return
      }
      if (delta > 0 && y - anchorY.current > 48) {
        setCollapsed(true)
        anchorY.current = y
      } else if (delta < 0 && anchorY.current - y > 16) {
        setCollapsed(false)
        anchorY.current = y
      }
    }
    window.addEventListener('scroll', onScroll, { capture: true, passive: true })
    return () => window.removeEventListener('scroll', onScroll, { capture: true })
  }, [enabled])

  return { collapsed, expand } as const
}
