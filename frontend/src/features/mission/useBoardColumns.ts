import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import type { ColumnSection, MissionBoardColumnId } from './missionProjection'
import { loadColumnOrder, moveColumn, persistColumnOrder } from './columnOrder'
import { DROP_SETTLE_DURATION, type ColumnSettleSnapshot } from './boardMotion'

const DRAG_THRESHOLD_PX = 5
const DRAG_BOUND_PAD_PX = 24

type DragGeometry = {
  readonly slots: readonly number[]
  readonly sizes: readonly number[]
  readonly centers: readonly number[]
  readonly gap: number
}

type PendingDrag = {
  readonly id: MissionBoardColumnId
  readonly pointerId: number
  readonly startX: number
  readonly startY: number
  readonly startCoord: number
  readonly element: HTMLElement
}

type DragState = {
  readonly id: MissionBoardColumnId
  readonly pointerId: number
  readonly startCoord: number
  readonly offset: number
  readonly sourceIndex: number
  readonly targetIndex: number
  readonly geometry: DragGeometry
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

function slotOffsetFor(drag: DragState, index: number): number {
  if (index === drag.sourceIndex) return drag.offset
  const step = (drag.geometry.sizes[drag.sourceIndex] ?? 0) + drag.geometry.gap
  if (drag.sourceIndex < drag.targetIndex && index > drag.sourceIndex && index <= drag.targetIndex) return -step
  if (drag.sourceIndex > drag.targetIndex && index >= drag.targetIndex && index < drag.sourceIndex) return step
  return 0
}

function dropSlotRect(drag: DragState): { readonly pos: number; readonly size: number } {
  const { slots, sizes } = drag.geometry
  const sourceSize = sizes[drag.sourceIndex] ?? 0
  if (drag.targetIndex > drag.sourceIndex) {
    const targetSlot = slots[drag.targetIndex] ?? 0
    const targetSize = sizes[drag.targetIndex] ?? sourceSize
    return { pos: targetSlot + targetSize - sourceSize, size: sourceSize }
  }
  return { pos: slots[drag.targetIndex] ?? 0, size: sourceSize }
}

function clampDragOffset(geometry: DragGeometry, sourceIndex: number, raw: number): number {
  const minOffset = (geometry.slots[0] ?? 0) - (geometry.slots[sourceIndex] ?? 0) - DRAG_BOUND_PAD_PX
  const lastIndex = geometry.slots.length - 1
  const maxOffset = lastIndex >= 0
    ? (geometry.slots[lastIndex]! + geometry.sizes[lastIndex]!) - ((geometry.slots[sourceIndex] ?? 0) + (geometry.sizes[sourceIndex] ?? 0)) + DRAG_BOUND_PAD_PX
    : 0
  return Math.max(minOffset, Math.min(maxOffset, raw))
}

export function useBoardColumns(source: readonly ColumnSection[], boardRef: RefObject<HTMLDivElement | null>, vertical = false) {
  const pendingRef = useRef<PendingDrag | null>(null)
  const dragRef = useRef<DragState | null>(null)
  const didDragRef = useRef(false)
  const clearDidDragTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const clearSettlingTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const settleTokenRef = useRef(0)
  const settleRef = useRef<ColumnSettleSnapshot | null>(null)
  const [columnOrder, setColumnOrder] = useState<readonly MissionBoardColumnId[]>(loadColumnOrder)
  const [drag, setDrag] = useState<DragState | null>(null)
  const [settlingId, setSettlingId] = useState<MissionBoardColumnId | null>(null)
  const [settleToken, setSettleToken] = useState(0)
  const sections = useMemo(() => source.length === 1 ? source : orderColumns(source, columnOrder), [source, columnOrder])

  const visibleOrder = sections.map(({ id }) => id)

  /** Geometry is read from the layout slots (offsetLeft/offsetWidth are transform-free). */
  const measureColumns = useCallback((): DragGeometry => {
    const board = boardRef.current
    if (!board) return { slots: [], sizes: [], centers: [], gap: 12 }
    const bounds = board.getBoundingClientRect()
    const slots: number[] = []
    const sizes: number[] = []
    const centers: number[] = []
    for (const { id } of sections) {
      const node = board.querySelector<HTMLElement>(`[data-mission-column-id="${id}"]`)
      if (!node) {
        slots.push(0); sizes.push(0); centers.push(0); continue
      }
      slots.push(vertical ? node.offsetTop : node.offsetLeft)
      sizes.push(vertical ? node.offsetHeight : node.offsetWidth)
      centers.push(vertical ? bounds.top - board.scrollTop + node.offsetTop + node.offsetHeight / 2
        : bounds.left - board.scrollLeft + node.offsetLeft + node.offsetWidth / 2)
    }
    const gap = slots.length > 1 ? Math.max(0, slots[1]! - (slots[0]! + sizes[0]!)) : 12
    return { slots, sizes, centers, gap }
  }, [sections, boardRef, vertical])

  /** Snapshot rendered centers (with live drag/spring transforms) before committing a reorder. */
  const captureVisualCenters = useCallback((): ReadonlyMap<string, number> => {
    const centers = new Map<string, number>()
    const board = boardRef.current
    if (!board) return centers
    const bounds = board.getBoundingClientRect()
    const origin = vertical ? bounds.top + board.clientTop - board.scrollTop : bounds.left + board.clientLeft - board.scrollLeft
    for (const { id } of sections) {
      const node = board.querySelector<HTMLElement>(`[data-mission-column-id="${id}"]`)
      if (!node) continue
      const rect = node.getBoundingClientRect()
      centers.set(id, (vertical ? rect.top + rect.height / 2 : rect.left + rect.width / 2) - origin)
    }
    return centers
  }, [boardRef, sections, vertical])

  const queueSettle = useCallback((draggedId: MissionBoardColumnId | null) => {
    settleTokenRef.current += 1
    const token = settleTokenRef.current
    settleRef.current = { centers: captureVisualCenters(), token }
    setSettleToken(token)
    if (clearSettlingTimer.current) { clearTimeout(clearSettlingTimer.current); clearSettlingTimer.current = null }
    setSettlingId(draggedId)
    if (draggedId) {
      clearSettlingTimer.current = setTimeout(() => { setSettlingId(null); clearSettlingTimer.current = null }, DROP_SETTLE_DURATION * 1000)
    }
  }, [captureVisualCenters])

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

  const markDidDrag = useCallback(() => {
    didDragRef.current = true
    if (clearDidDragTimer.current) clearTimeout(clearDidDragTimer.current)
    clearDidDragTimer.current = setTimeout(() => { didDragRef.current = false }, 140)
  }, [])

  const consumeDragged = useCallback((): boolean => {
    if (!didDragRef.current) return false
    didDragRef.current = false
    if (clearDidDragTimer.current) { clearTimeout(clearDidDragTimer.current); clearDidDragTimer.current = null }
    return true
  }, [])

  const startColumnDrag = (id: MissionBoardColumnId, event: ReactPointerEvent<HTMLElement>) => {
    if (sections.length <= 1 || event.button !== 0) return
    const target = event.target as HTMLElement | null
    if (target?.closest('button:not(.col__grip), a, input, textarea, select, summary, [data-board-action]')) return
    if (pendingRef.current?.pointerId === event.pointerId || dragRef.current?.pointerId === event.pointerId) return
    const sourceIndex = visibleOrder.indexOf(id)
    if (sourceIndex < 0) return
    pendingRef.current = {
      id,
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      startCoord: vertical ? event.clientY : event.clientX,
      element: event.currentTarget,
    }
  }

  const updatePointerMove = useCallback((event: PointerEvent | ReactPointerEvent<HTMLElement>) => {
    const coordinate = vertical ? event.clientY : event.clientX
    const pending = pendingRef.current
    if (pending && pending.pointerId === event.pointerId && !dragRef.current) {
      if (Math.hypot(event.clientX - pending.startX, event.clientY - pending.startY) < DRAG_THRESHOLD_PX) return
      const sourceIndex = visibleOrder.indexOf(pending.id)
      if (sourceIndex < 0) { pendingRef.current = null; return }
      const geometry = measureColumns()
      pendingRef.current = null
      didDragRef.current = true
      if (clearSettlingTimer.current) { clearTimeout(clearSettlingTimer.current); clearSettlingTimer.current = null }
      setSettlingId(null)
      settleRef.current = null
      window.getSelection?.()?.removeAllRanges?.()
      try { pending.element.setPointerCapture?.(pending.pointerId) } catch { /* synthetic event */ }
      const offset = clampDragOffset(geometry, sourceIndex, coordinate - pending.startCoord)
      const targetIndex = dropIndexAt(geometry.centers, (geometry.centers[sourceIndex] ?? coordinate) + offset, sourceIndex)
      setDragging({ id: pending.id, pointerId: pending.pointerId, startCoord: pending.startCoord, offset, sourceIndex, targetIndex, geometry })
      return
    }
    const state = dragRef.current
    if (!state || state.pointerId !== event.pointerId) return
    const offset = clampDragOffset(state.geometry, state.sourceIndex, coordinate - state.startCoord)
    const targetIndex = dropIndexAt(state.geometry.centers, (state.geometry.centers[state.sourceIndex] ?? coordinate) + offset, state.sourceIndex)
    if (offset !== state.offset || targetIndex !== state.targetIndex) {
      setDragging({ ...state, offset, targetIndex })
    }
  }, [measureColumns, vertical, visibleOrder])

  const moveColumnDrag = (event: ReactPointerEvent<HTMLElement>) => {
    updatePointerMove(event)
  }

  const endColumnDrag = useCallback((cancel = false) => {
    pendingRef.current = null
    const state = dragRef.current
    if (state) {
      markDidDrag()
      queueSettle(state.id)
    }
    setDragging(null)
    if (state && !cancel) commitDrag(state)
  }, [commitDrag, markDidDrag, queueSettle])

  useEffect(() => {
    const onMove = (event: PointerEvent) => {
      if (!pendingRef.current && !dragRef.current) return
      updatePointerMove(event)
    }
    const onUp = (event: PointerEvent) => {
      const activeId = dragRef.current?.pointerId ?? pendingRef.current?.pointerId
      if (activeId == null || activeId !== event.pointerId) return
      endColumnDrag(event.type === 'pointercancel')
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
    }
  }, [updatePointerMove, endColumnDrag])

  useEffect(() => () => {
    if (clearDidDragTimer.current) clearTimeout(clearDidDragTimer.current)
    if (clearSettlingTimer.current) clearTimeout(clearSettlingTimer.current)
  }, [])

  useLayoutEffect(() => {
    if (settleRef.current?.token === settleToken) settleRef.current = null
  }, [settleToken])

  useEffect(() => {
    if (!drag) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); endColumnDrag(true) } }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [drag, endColumnDrag])

  const shiftColumn = (id: MissionBoardColumnId, delta: number) => {
    const from = visibleOrder.indexOf(id)
    const to = Math.max(0, Math.min(visibleOrder.length - 1, from + delta))
    if (from < 0 || to === from) return
    queueSettle(null)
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

  const slotShift = (index: number) => (drag ? slotOffsetFor(drag, index) : 0)
  const dropSlot = drag ? dropSlotRect(drag) : null

  return { sections, columnOrder, visibleOrder, drag, settlingId, settleToken, settleRef, dropSlot, slotShift, consumeDragged, startColumnDrag, moveColumnDrag, endColumnDrag, onColumnKeyDown }
}
