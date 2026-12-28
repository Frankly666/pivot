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
import { triggerBoardShockwave, type ShockwaveOrigin } from './ShockwaveLayer'

export { registerGlobalComposerFocus }

type OpenFn = () => void
type SeedFn = (text: string) => void
type DraftFn = (text: string) => void
const openers = new Set<OpenFn>()
const seeders = new Set<SeedFn>()
const draftListeners = new Set<DraftFn>()
let pendingOpen = false
let pendingFocus = false
let pendingSeed: string | null = null
let sharedGlobalDraft = ''
let dispatchOpener: HTMLElement | null = null

export function readSharedGlobalDraft(): string {
  return sharedGlobalDraft
}

export function writeSharedGlobalDraft(text: string): void {
  if (sharedGlobalDraft === text) return
  sharedGlobalDraft = text
  draftListeners.forEach((fn) => fn(text))
}

export function subscribeSharedGlobalDraft(listener: DraftFn): () => void {
  draftListeners.add(listener)
  return () => { draftListeners.delete(listener) }
}

const DRAWER_SELECTOR = '[data-mc="global-super-agent-drawer"], [data-orca-chat-panel][data-right-drawer="global"]'

function insideGlobalDrawer(node: Element | null): boolean {
  if (!node || typeof node.closest !== 'function') return false
  return node.closest(DRAWER_SELECTOR) !== null
}

function focusableOpener(node: HTMLElement | null): node is HTMLElement {
  if (!node || node === document.body || typeof node.focus !== 'function') return false
  if (node.isConnected === false) return false
  if (typeof node.closest === 'function' && node.closest('[inert]')) return false
  if (typeof node.getClientRects === 'function') {
    try {
      if (!node.getClientRects().length) return false
    } catch {
      // Minimal DOM doubles do not implement layout; keep the element eligible.
    }
  }
  return true
}

/** Remember the trigger before the drawer opens or steals focus. */
function captureDispatchOpener(): void {
  if (typeof document === 'undefined') return
  const active = document.activeElement
  if (!active || active === document.body || insideGlobalDrawer(active)) return
  dispatchOpener = active as HTMLElement
}

/**
 * Restore focus to the element that opened the global drawer, but only while
 * the drawer still owns focus (or focus fell back to body after unmount).
 * Never yank focus away from a control the user moved to explicitly.
 */
export function restoreGlobalDispatchFocus(container?: Element | null): void {
  if (typeof document === 'undefined') return
  const opener = dispatchOpener
  dispatchOpener = null
  if (!focusableOpener(opener)) return
  const active = document.activeElement as HTMLElement | null
  const drawer = container ?? document.querySelector?.(DRAWER_SELECTOR) ?? null
  const inside = !!drawer && !!active && (active === drawer || (typeof drawer.contains === 'function' && drawer.contains(active)))
  const fellBack = !active || active === document.body || active.isConnected === false
  if (!inside && !fellBack) return
  opener.focus({ preventScroll: true })
}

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
export function requestGlobalDispatch(seed?: string, origin?: HTMLElement | ShockwaveOrigin | null): void {
  captureDispatchOpener()
  if (origin !== null) triggerBoardShockwave(origin)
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
  captureDispatchOpener()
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
