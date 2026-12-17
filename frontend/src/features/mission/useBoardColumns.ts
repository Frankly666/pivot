import { useCallback, useEffect, useMemo, useRef, useState, type RefObject, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import type { ColumnSection, MissionBoardColumnId } from './missionProjection'
import { loadColumnOrder, moveColumn, persistColumnOrder } from './columnOrder'

type DragState = {
  readonly id: MissionBoardColumnId
  readonly startCoord: number
  readonly offset: number
  readonly targetIndex: number
}

/** Pointer coordinate → insertion index using the column midlines (MOTION.md). */
export function dropIndexAt(centers: readonly number[], coordinate: number, sourceIndex: number): number {
  let index = 0
  for (const center of centers) if (coordinate >= center) index += 1
  const insertion = Math.max(0, Math.min(centers.length, index))
  return Math.max(0, Math.min(centers.length - 1, insertion > sourceIndex ? insertion - 1 : insertion))
}

/** Column reorder is display-only: the exact same task-state sections are returned in a new order. */
export function orderColumns(sections: readonly ColumnSection[], order: readonly MissionBoardColumnId[]): readonly ColumnSection[] {
  return order.map((id) => sections.find((section) => section.id === id)).filter((section): section is ColumnSection => !!section)
}

export function useBoardColumns(source: readonly ColumnSection[], boardRef: RefObject<HTMLDivElement | null>, vertical = false) {
  const dragRef = useRef<DragState | null>(null)
  const [columnOrder, setColumnOrder] = useState<readonly MissionBoardColumnId[]>(loadColumnOrder)
  const [drag, setDrag] = useState<DragState | null>(null)
  const sections = useMemo(() => source.length === 1 ? source : orderColumns(source, columnOrder), [source, columnOrder])

  const visibleOrder = sections.map(({ id }) => id)

  /** Geometry is read from the layout slots (offsetLeft/offsetWidth are transform-free). */
  const columnCenters = useCallback((): readonly number[] => {
    const board = boardRef.current
    if (!board) return []
    const bounds = board.getBoundingClientRect()
    return sections.map(({ id }) => {
      const node = board.querySelector<HTMLElement>(`[data-mission-column-id="${id}"]`)
      if (!node) return 0
      return vertical ? bounds.top - board.scrollTop + node.offsetTop + node.offsetHeight / 2
        : bounds.left - board.scrollLeft + node.offsetLeft + node.offsetWidth / 2
    })
  }, [sections, boardRef, vertical])

  const commitDrag = useCallback((state: DragState) => {
    const target = visibleOrder[state.targetIndex]
    if (!target || !visibleOrder.includes(state.id)) return
    const next = moveColumn(columnOrder, state.id, columnOrder.indexOf(target))
    if (next.some((id, index) => id !== columnOrder[index])) {
      setColumnOrder(next)
      persistColumnOrder(next)
    }
  }, [columnOrder, visibleOrder])

  const setDragging = (state: DragState | null) => { dragRef.current = state; setDrag(state) }

  const startColumnDrag = (id: MissionBoardColumnId, event: ReactPointerEvent<HTMLButtonElement>) => {
    const sourceIndex = visibleOrder.indexOf(id)
    if (sourceIndex < 0 || event.button !== 0) return
    event.preventDefault()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    setDragging({ id, startCoord: vertical ? event.clientY : event.clientX, offset: 0, targetIndex: sourceIndex })
  }
  const moveColumnDrag = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const state = dragRef.current
    if (!state) return
    const coordinate = vertical ? event.clientY : event.clientX
    const offset = coordinate - state.startCoord
    const targetIndex = dropIndexAt(columnCenters(), coordinate, visibleOrder.indexOf(state.id))
    setDragging({ ...state, offset, targetIndex })
  }
  const endColumnDrag = (cancel = false) => {
    const state = dragRef.current
    setDragging(null)
    if (state && !cancel) commitDrag(state)
  }

  useEffect(() => {
    if (!drag) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); endColumnDrag(true) } }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  const shiftColumn = (id: MissionBoardColumnId, delta: number) => {
    const from = visibleOrder.indexOf(id)
    const to = Math.max(0, Math.min(visibleOrder.length - 1, from + delta))
    if (from < 0 || to === from) return
    const next = moveColumn(columnOrder, id, columnOrder.indexOf(visibleOrder[to]!))
    setColumnOrder(next)
    persistColumnOrder(next)
  }
  const onColumnKeyDown = (id: MissionBoardColumnId, event: ReactKeyboardEvent<HTMLButtonElement>) => {
    const before = vertical ? 'ArrowUp' : 'ArrowLeft'
    const after = vertical ? 'ArrowDown' : 'ArrowRight'
    if (!event.altKey || (event.key !== before && event.key !== after)) return
    event.preventDefault()
    shiftColumn(id, event.key === before ? -1 : 1)
  }

  return { sections, columnOrder, visibleOrder, drag, startColumnDrag, moveColumnDrag, endColumnDrag, onColumnKeyDown }
}
