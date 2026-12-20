/** Align the selected track with slot two, or keep it clear of the overlay
 * when two full tracks do not fit. The first track stays at the left edge. */
export function columnScrollTarget(offset: number, width: number, inset: number, second: number, available: number) {
  const target = Math.max(inset, Math.min(second, available - width - inset))
  return Math.max(0, offset - target)
}

/**
 * Pick the first lane that has real board content as the alignment anchor.
 *
 * The all-tasks board always keeps the local "本机待办" lane mounted. When it
 * is empty, using that lane as the first slot wastes the whole left side of
 * the reduced board after opening a task in a later lane. Keep the four-lane
 * board mounted, but let the first populated lane occupy the first visible
 * slot while the drawer is open.
 */
export function revealAnchorIndex(hasContent: readonly boolean[]): number {
  const index = hasContent.findIndex(Boolean)
  return index < 0 ? 0 : index
}

export interface RevealColumnBox {
  readonly offsetLeft: number
  readonly offsetWidth: number
}

/** Compute the board scroll position independently from the DOM side effects.
 * Keeping this calculation pure makes the dock/reveal geometry testable at the
 * same lane widths used by the desktop board. */
export function revealScrollLeft(
  columns: readonly RevealColumnBox[], hasContent: readonly boolean[], selectedIndex: number, available: number,
): number | null {
  const selected = columns[selectedIndex]
  if (!selected) return null
  const anchorIndex = revealAnchorIndex(hasContent)
  const anchor = columns[anchorIndex] ?? columns[0]
  if (!anchor) return null
  const second = columns[anchorIndex + 1] ?? anchor
  // Convert to coordinates relative to the first populated lane, then add its
  // physical offset back. This matters when one or more empty lanes precede
  // the anchor. Passing the raw offset would produce zero and leave the task
  // behind the dock.
  const base = anchor.offsetLeft
  return base + columnScrollTarget(selected.offsetLeft - base, selected.offsetWidth, 0,
    second.offsetLeft - base, available)
}

/** A closed panel leaves all four columns visible, so no scroll is needed. */
export function revealColumn(board: HTMLElement, column: HTMLElement, reduce: boolean) {
  const workspace = board.closest('.pivot-workspace')
  const dock = workspace?.querySelector<HTMLElement>('[data-task-drawer-frame]')
    ?? workspace?.querySelector<HTMLElement>('[data-orca-chat-panel]')
  if (!column || !dock) return
  const available = Math.max(0, dock.getBoundingClientRect().left - board.getBoundingClientRect().left)
  const pad = parseFloat(getComputedStyle(board).paddingInlineStart) || 0
  const columns = board.querySelectorAll<HTMLElement>('[data-mission-column-id]')
  const first = columns[0]
  if (!first) return
  const selectedIndex = Array.from(columns).indexOf(column)
  const left = revealScrollLeft(
    Array.from(columns, lane => ({ offsetLeft: lane.offsetLeft, offsetWidth: lane.offsetWidth })),
    Array.from(columns, lane => !!lane.querySelector('[data-mission-card-id], .board-todo')),
    selectedIndex, available,
  )
  if (left === null) return
  board.scrollTo({ left: Math.max(0, left - pad), behavior: reduce ? 'instant' : 'smooth' })
  return true
}

/** Only move enough to keep the keyboard-focused track clear of the dock. */
export function focusedColumnDelta(left: number, right: number, visibleLeft: number, visibleRight: number) {
  if (left < visibleLeft) return left - visibleLeft
  return Math.max(0, right - visibleRight)
}

export function exposeFocusedColumn(board: HTMLElement, column: HTMLElement) {
  const left = board.getBoundingClientRect().left + board.clientLeft
  const bounds = column.getBoundingClientRect()
  const delta = focusedColumnDelta(bounds.left, bounds.right, left, left + board.clientWidth)
  if (delta) board.scrollBy({ left: delta, behavior: 'instant' })
}

/** Follow layout while the user is still reading the selected pair of columns. */
export function followColumn(board: HTMLElement, column: HTMLElement) {
  let frame = 0
  let manual = false
  const wheel = (event: WheelEvent) => {
    if (event.deltaX || (event.shiftKey && event.deltaY)) manual = true
  }
  const keyboard = (event: KeyboardEvent) => {
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') manual = true
  }
  const focus = (event: FocusEvent) => {
    if (event.target instanceof Element) {
      const focused = event.target.closest('[data-mission-column-id]')
      if (focused && focused !== column) manual = true
    }
  }
  const pointer = (event: PointerEvent) => {
    if (event.target === board || event.pointerType === 'touch') manual = true
  }
  const resize = () => {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => {
      if (!manual && board.contains(column)) revealColumn(board, column, true)
    })
  }
  const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(resize) : undefined
  observer?.observe(board)
  observer?.observe(column)
  board.addEventListener('wheel', wheel, { passive: true })
  board.addEventListener('keydown', keyboard)
  board.addEventListener('pointerdown', pointer)
  board.addEventListener('focusin', focus)
  return () => {
    observer?.disconnect()
    cancelAnimationFrame(frame)
    board.removeEventListener('wheel', wheel)
    board.removeEventListener('keydown', keyboard)
    board.removeEventListener('pointerdown', pointer)
    board.removeEventListener('focusin', focus)
  }
}
