/** Align the selected track with slot two, or keep it clear of the overlay
 * when two full tracks do not fit. The first track stays at the left edge. */
export function columnScrollTarget(offset: number, width: number, inset: number, second: number, available: number) {
  const target = Math.max(inset, Math.min(second, available - width - inset))
  return Math.max(0, offset - target)
}

/** A closed panel leaves all four columns visible, so no scroll is needed. */
export function revealColumn(board: HTMLElement, column: HTMLElement, reduce: boolean) {
  const panel = board.closest('.pivot-workspace')?.querySelector<HTMLElement>('[data-orca-chat-panel]')
  if (!column || !panel) return
  const available = panel.offsetLeft + (panel.offsetParent?.getBoundingClientRect().left ?? 0)
    - board.getBoundingClientRect().left
  const columns = board.querySelectorAll<HTMLElement>('[data-mission-column-id]')
  const first = columns[0]
  if (!first) return
  const left = columnScrollTarget(column.offsetLeft, column.offsetWidth, first.offsetLeft,
    columns[1]?.offsetLeft ?? first.offsetLeft, available)
  board.scrollTo({ left, behavior: reduce ? 'instant' : 'smooth' })
  return true
}
