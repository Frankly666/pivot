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
  return () => {
    observer?.disconnect()
    cancelAnimationFrame(frame)
    board.removeEventListener('wheel', wheel)
    board.removeEventListener('keydown', keyboard)
    board.removeEventListener('pointerdown', pointer)
  }
}
