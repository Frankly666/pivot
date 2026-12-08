/* SA-44 REWORK · focus path for the ONE right-drawer composer.
 *
 * Port of /workspace/multica packages/views/issues/components/composer-focus.ts
 * (Map<issueId, focus fns>, newest mount answers) via composer-focus.ts in
 * src/vendor/multica/product. requestGlobalDispatch() opens the drawer and
 * QUEUES a focus request; the pending focus is flushed by
 * registerGlobalComposerFocus() when the composer actually mounts (the fix for
 * the first-open focus race). No DOM selectors. */
import { composerFocusFor } from '../../vendor/multica/product/composer-focus'
import { flushPendingGlobalFocus, registerGlobalComposerFocus } from './composerFocusBridge'

export { registerGlobalComposerFocus }

type OpenFn = () => void
const openers = new Set<OpenFn>()
let pendingFocus = false

/** Mounted by MissionControlStage: opens the global right drawer. */
export function subscribeGlobalDispatch(open: OpenFn): () => void {
  openers.add(open)
  return () => { openers.delete(open) }
}

/** SA-44 focus path (AppShell.focusDispatch, PageHeader New, column +, rail New). */
export function requestGlobalDispatch(): void {
  openers.forEach((open) => open())
  const focus = composerFocusFor('global')
  if (focus) focus()
  else pendingFocus = true
}

/** Focus the right drawer's composer without toggling the drawer (notes → composer). */
export function focusGlobalComposer(): void {
  const focus = composerFocusFor('global')
  if (focus) focus()
  else pendingFocus = true
}

/** Called by the bridge on composer mount. */
export function flushGlobalFocus(): void {
  if (!pendingFocus) return
  pendingFocus = false
  composerFocusFor('global')?.()
}

flushPendingGlobalFocus(flushGlobalFocus)
