import { Component, createRef, type ReactNode, type RefObject } from 'react'
import { UI_EASE_OUT_CSS, UI_MOTION_DURATION } from './boardMotion'

type Frame = {
  lanes: ReadonlyMap<string, string>
  scope: string
  connected: boolean
  dragging: boolean
}
type Props = Frame & { reduce: boolean; board: RefObject<HTMLDivElement | null>; children: ReactNode }
type Change = { id: string; from: DOMRect; focus?: 'select' | 'goal' }
type Before = Change[] | null

/** A task and its gate can arrive separately. Refining the label in place
 * should restore a remounted button, but never cause a second flight. */
function track(lane: string) {
  return lane === 'other' ? 'attention' : lane === 'archived' ? 'completed' : lane
}

export function transitions(before: Frame, after: Frame) {
  if (!before.connected || !after.connected || before.scope !== after.scope || before.dragging || after.dragging ||
    before.lanes === after.lanes) return []
  const changed: string[] = []
  for (const [id, lane] of after.lanes) {
    const previous = before.lanes.get(id)
    if (previous && previous !== lane) changed.push(id)
  }
  return changed
}

export function boardCard(board: HTMLElement | null, id: string) {
  return board?.querySelector<HTMLElement>(`[data-mission-card-id="${CSS.escape(id)}"]`)
}

function visible(box: DOMRect, viewport: DOMRect) {
  return box.width > 0 && box.height > 0 && box.right > viewport.left && box.left < viewport.right &&
    box.bottom > viewport.top && box.top < viewport.bottom
}

/** Read actual positions only on a lane change, before React replaces the
 * previous subtree. The drawing crosses independent column scrollports;
 * one interactive card remains at the destination. */
export class BoardTransitions extends Component<Props, object, Before> {
  private live = createRef<HTMLSpanElement>()
  private flights = new Map<string, () => void>()

  getSnapshotBeforeUpdate(prev: Props): Before {
    const board = this.props.board.current
    const ids = transitions(prev, this.props)
    if (!ids.length || !board) return null
    const changes: Change[] = []
    for (const id of ids) {
      const node = boardCard(board, id)
      if (!node) continue
      const focus = node.contains(document.activeElement)
        ? document.activeElement?.matches('select') ? 'select' : 'goal' : undefined
      changes.push({ id, from: node.getBoundingClientRect(), focus })
    }
    return changes
  }

  componentDidUpdate(prev: Props, _state: object, before?: Before) {
    if (prev.scope !== this.props.scope || this.props.dragging || this.props.reduce || !this.props.connected) this.stop()
    const board = this.props.board.current
    if (!before || !board) return
    const animate = !this.props.reduce && !document.hidden && !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const viewport = board.getBoundingClientRect()
    const moves = before.flatMap(change => {
      const node = boardCard(board, change.id)
      if (!node) return []
      const lane = this.props.lanes.get(change.id)!
      const fly = animate && track(prev.lanes.get(change.id)!) !== track(lane)
      return [{ ...change, node, to: node.getBoundingClientRect(), fly }]
    })
    const scrollX = board.scrollLeft
    const scrollY = board.scrollTop
    for (const { id, node, focus, from, to, fly } of moves) {
      this.flights.get(id)?.()
      if (focus && (document.activeElement === document.body || !document.activeElement)) {
        const target = (focus === 'select' && node.querySelector<HTMLElement>('select:enabled')) || node.querySelector<HTMLElement>('.card__goal')
        target?.focus({ preventScroll: true })
      }
      if (this.live.current) {
        const title = node.querySelector('.card__goal')?.textContent ?? ''
        this.live.current.textContent = `${title.slice(0, 32)}，${node.querySelector('.card__activity-word')?.textContent}`
      }
      if (!fly || !node.animate || (!visible(to, viewport) && !visible(from, viewport))) continue
      const dest = visible(to, viewport) ? to : from
      const both = visible(to, viewport) && visible(from, viewport)
      const ghost = node.cloneNode(true) as HTMLElement
      ghost.removeAttribute('data-mission-card-id')
      ghost.setAttribute('aria-hidden', 'true')
      ghost.inert = true
      ghost.dataset.boardFlight = id
      Object.assign(ghost.style, {
        position: 'absolute', pointerEvents: 'none', zIndex: '8', margin: '0',
        left: `${dest.left - viewport.left + scrollX}px`, top: `${dest.top - viewport.top + scrollY}px`,
        width: `${dest.width}px`,
      })
      board.append(ghost)
      node.style.opacity = '0'
      const entering = dest === to
      const animation = ghost.animate([
        { transform: both ? `translate(${from.left - to.left}px, ${from.top - to.top}px)` : entering ? 'translateY(8px)' : 'none', opacity: entering ? .7 : .96 },
        { transform: entering ? 'translate(0, 0)' : 'translateY(-8px)', opacity: entering ? 1 : 0 },
      ], { duration: UI_MOTION_DURATION.standard * 1000, easing: UI_EASE_OUT_CSS })
      const cleanup = () => {
        ghost.remove()
        node.style.removeProperty('opacity')
        this.flights.delete(id)
        board.removeEventListener('scroll', cleanup, true)
        animation.onfinish = animation.oncancel = null
        animation.cancel()
      }
      this.flights.set(id, cleanup)
      board.addEventListener('scroll', cleanup, true)
      animation.onfinish = animation.oncancel = cleanup
    }
  }

  private stop() { this.flights.forEach(cancel => cancel()) }
  componentWillUnmount() { this.stop() }

  render() {
    return <>
      <span className="board-live" ref={this.live} role="status" aria-atomic="true" />
      {this.props.children}
    </>
  }
}
