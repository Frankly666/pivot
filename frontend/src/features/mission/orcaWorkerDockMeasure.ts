/* P0 dialog-orca · Orca `WorkerDockPill.tsx` / `WorkerDockRoster.tsx` geometry.
 *
 * The chip's footprint is measured — not guessed — and Orca writes three
 * variables: the transcript's end room (`--native-chat-worker-chip-room`),
 * Jump-to-latest's lift (`--native-chat-worker-jump-lift`) and the pane's
 * least transcript height (`--native-chat-worker-chip-floor`). Pivot2's
 * scroller/node refs are supplied by OrcaChatTranscript; everything below is
 * Orca's own formula and ResizeObserver policy.
 */
const CHIP_ROOM = '--native-chat-worker-chip-room'
const JUMP_LIFT = '--native-chat-worker-jump-lift'
const CHIP_FLOOR = '--native-chat-worker-chip-floor'

function write(element: HTMLElement, name: string, value: string): void {
  if (element.style.getPropertyValue(name) !== value) element.style.setProperty(name, value)
}

/** Read from the chip's row, the chip and the panel+chip stack, again only
 * when that stack changes height. `scope` is Orca's `workerDockScope`:
 * `workerChipAnchor(row)?.parentElement`, the message list's inner column (or
 * its parent), which is an ANCESTOR of the viewport / inset / jump readers;
 * `pane` is the chat root, for its chip floor. */
export function orcaWorkerRosterMeasuredVars(input: {
  readonly row: HTMLElement | null
  readonly chip: HTMLElement | null
  readonly stack: HTMLElement | null
  readonly scope: HTMLElement | null
  readonly pane: HTMLElement
  readonly open: boolean
}): () => void {
  const { row, chip, stack, scope, pane, open } = input
  if (!row || !chip || !stack || !scope || typeof ResizeObserver === 'undefined') return () => {}
  const place = () => {
    const folded = chip.offsetHeight
    const above = Math.max(0, row.getBoundingClientRect().top - chip.getBoundingClientRect().bottom)
    write(scope, CHIP_ROOM, `${above + folded}px`)
    write(pane, CHIP_FLOOR, `${above + folded}px`)
    // Jump keeps its 12px rest above the chip, and 8px above the open panel.
    write(scope, JUMP_LIFT, `${above + (open ? stack.offsetHeight + 8 : folded + 12)}px`)
  }
  const heights = new Map<Element, number>()
  const observer = new ResizeObserver((entries) => {
    let changed = false
    for (const entry of entries) {
      const height = entry.borderBoxSize[0]?.blockSize ?? entry.contentRect.height
      changed = changed || heights.get(entry.target) !== height
      heights.set(entry.target, height)
    }
    if (changed) place()
  })
  observer.observe(stack)
  place()
  return () => {
    observer.disconnect()
    scope.style.removeProperty(CHIP_ROOM)
    scope.style.removeProperty(JUMP_LIFT)
    pane.style.removeProperty(CHIP_FLOOR)
  }
}
