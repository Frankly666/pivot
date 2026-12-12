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
type SeedFn = (text: string) => void
const openers = new Set<OpenFn>()
const seeders = new Set<SeedFn>()
let pendingOpen = false
let pendingFocus = false
let pendingSeed: string | null = null

/** Mounted by MissionControlStage: opens the global right drawer. */
export function subscribeGlobalDispatch(open: OpenFn): () => void {
  openers.add(open)
  if (pendingOpen) {
    pendingOpen = false
    open()
  }
  return () => { openers.delete(open) }
}

/** SA-84 #2: the mounted right drawer takes the rail input's text into its composer. */
export function subscribeGlobalSeed(apply: SeedFn): () => void {
  seeders.add(apply)
  return () => { seeders.delete(apply) }
}

/** The text a submit left while the drawer was closed; the drawer consumes it once on mount. */
export function takeGlobalSeed(): string | null {
  const text = pendingSeed
  pendingSeed = null
  return text
}

/** SA-44 focus path (AppShell.focusDispatch, PageHeader New, column +, rail New).
 *  SA-84 #2: an optional text is handed to the drawer's composer (rail input submit). */
export function requestGlobalDispatch(seed?: string): void {
  // The rail is interactive before the lazy board has mounted.
  pendingOpen = !openers.size
  openers.forEach((open) => open())
  const text = typeof seed === 'string' ? seed.trim() : ''
  if (text) {
    if (seeders.size > 0) seeders.forEach((apply) => apply(text))
    else pendingSeed = text
  }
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
