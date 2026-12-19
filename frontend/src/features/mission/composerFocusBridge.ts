/* Tiny bridge to avoid a circular import between globalDispatch.ts (openers)
 * and the vendored composer-focus.ts registry. The composer calls
 * registerGlobalComposerFocus() on mount; this module then flushes any queued
 * focus request from globalDispatch.ts. */
import { registerComposerFocus } from '../../vendor/multica/product/composer-focus'

let flush: (() => void) | null = null

export function flushPendingGlobalFocus(fn: () => void): void {
  flush = fn
}

export function registerGlobalComposerFocus(issueId: string, focus: () => void): () => void {
  const unregister = registerComposerFocus(issueId, focus)
  if (issueId === 'global') flush?.()
  return unregister
}
