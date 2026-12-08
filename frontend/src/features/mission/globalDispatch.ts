/* SA-44 · Global Super Agent dispatch lives in the RIGHT drawer.
 *
 * Port of /workspace/multica packages/views/issues/components/composer-focus.ts
 * ("The mounted comment composers, by issue, so a shortcut can reach the one
 * for the issue in front of the user. The newest mount answers"), retargeted to
 * the one global drawer composer: AppShell / PageHeader / column + / rail New
 * all call requestGlobalDispatch() instead of querying
 * `.mc-panel__dispatch textarea` (the SA-33 left-rail focus path is abolished).
 *
 * Multica's registry keeps focus functions, not DOM selectors; Pivot keeps the
 * same shape so the drawer's MissionComposer textarea owns its own focus. */
type FocusFn = () => void
type OpenFn = () => void

const openers = new Set<OpenFn>()
let focus: FocusFn | null = null

/** Mounted by MissionControlStage: opens the global right drawer. */
export function subscribeGlobalDispatch(open: OpenFn): () => void {
  openers.add(open)
  return () => { openers.delete(open) }
}

/** Registered by the global drawer once its composer textarea is mounted. */
export function registerGlobalComposerFocus(fn: FocusFn): () => void {
  focus = fn
  return () => { if (focus === fn) focus = null }
}

/** SA-44 focus path (AppShell.focusDispatch, PageHeader New, column +, rail New). */
export function requestGlobalDispatch(): void {
  openers.forEach((open) => open())
  focus?.()
}

/** Focus the right drawer's composer without toggling the drawer (notes → composer). */
export function focusGlobalComposer(): void {
  focus?.()
}
