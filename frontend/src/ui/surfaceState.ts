import { useEffect } from 'react'

type Target = 'body' | 'html'

const counts = new Map<string, number>()

function elementFor(target: Target): HTMLElement | null {
  if (typeof document === 'undefined') return null
  return target === 'html' ? document.documentElement : document.body
}

/**
 * Reference-counted boolean data attribute on `body` or `html`.
 * Allows CSS rules to match O(1) attribute selectors instead of global `:has()`.
 */
export function setSurfaceFlag(attr: string, active: boolean, target: Target = 'body'): () => void {
  if (!active) return () => {}
  const key = `${target}:${attr}`
  const next = (counts.get(key) ?? 0) + 1
  counts.set(key, next)
  const el = elementFor(target)
  if (el?.dataset && next === 1) el.dataset[attr] = 'true'
  let released = false
  return () => {
    if (released) return
    released = true
    const count = (counts.get(key) ?? 1) - 1
    if (count <= 0) {
      counts.delete(key)
      const node = elementFor(target)
      if (node?.dataset) delete node.dataset[attr]
    } else {
      counts.set(key, count)
    }
  }
}

export function useBodyFlag(attr: string, active: boolean, target: Target = 'body'): void {
  useEffect(() => {
    if (!active) return
    return setSurfaceFlag(attr, true, target)
  }, [attr, active, target])
}
