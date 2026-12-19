import { Component, createRef, type ReactNode, type RefObject } from 'react'
import { UI_EASE_OUT_CSS, UI_MOTION_DURATION } from './boardMotion'

type Frame = {
  lanes: ReadonlyMap<string, string>
  scope: string
  connected: boolean
  dragging: boolean
}
type Props = Frame & { reduce: boolean; board: RefObject<HTMLDivElement | null>; children: ReactNode }
type Before = { count: number; id?: string; from?: DOMRect; focus?: 'select' | 'goal' } | null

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
  private flight?: { id: string; cancel: () => void }

  getSnapshotBeforeUpdate(prev: Props): Before {
    const board = this.props.board.current
    const ids = transitions(prev, this.props)
    if (!ids.length || !board) return null

    // Never measure every card in a batch. Only a focused control needs
    // to survive the remount when its destination column changes.
    const active = document.activeElement
    const focused = active && board.contains(active)
      ? active.closest('[data-mission-card-id]')?.getAttribute('data-mission-card-id') : null
    if (focused && ids.includes(focused)) {
      return { count: ids.length, id: focused, focus: active?.matches('select') ? 'select' : 'goal' }
    }
    if (ids.length > 1) return { count: ids.length }
    const id = ids[0]
    const animate = !this.flight && !this.props.reduce && !document.hidden &&
      !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches &&
      track(prev.lanes.get(id)!) !== track(this.props.lanes.get(id)!)
    return { count: 1, id, from: animate ? boardCard(board, id)?.getBoundingClientRect() : undefined }
  }

  componentDidUpdate(prev: Props, _state: object, before?: Before) {
    const { scope, dragging, reduce, connected, lanes } = this.props
    if (this.flight && (before || prev.scope !== scope || dragging || reduce || !connected || !lanes.has(this.flight.id))) {
      this.flight.cancel()
    }
    const board = this.props.board.current
    if (!before || !board) return
    const { count, id, from, focus } = before
    const node = id && boardCard(board, id)
    if (this.live.current) {
      if (count > 1) this.live.current.textContent = `${count} 项任务状态已更新`
      else if (node) {
        const title = node.querySelector('.card__goal')?.textContent ?? ''
        this.live.current.textContent = `${title.slice(0, 32)}，${node.querySelector('.card__activity-word')?.textContent ?? ''}`
      }
    }
    if (!node || !id) return
    if (focus && (document.activeElement === document.body || !document.activeElement)) {
      const target = (focus === 'select' && node.querySelector<HTMLElement>('select:enabled')) || node.querySelector<HTMLElement>('.card__goal')
      target?.focus({ preventScroll: true })
    }
    if (!from || !node.animate) return
    const viewport = board.getBoundingClientRect()
    const to = node.getBoundingClientRect()
    const entering = visible(to, viewport)
    const leaving = visible(from, viewport)
    if (!entering && !leaving) return
    const dest = entering ? to : from
    const ghost = node.cloneNode(true) as HTMLElement
    ghost.removeAttribute('data-mission-card-id')
    ghost.querySelectorAll('[id]').forEach(element => element.removeAttribute('id'))
    ghost.setAttribute('aria-hidden', 'true')
    ghost.inert = true
    ghost.dataset.boardFlight = id
    Object.assign(ghost.style, {
      position: 'absolute', pointerEvents: 'none', zIndex: '8', margin: '0',
      left: `${dest.left - viewport.left + board.scrollLeft}px`, top: `${dest.top - viewport.top + board.scrollTop}px`,
      width: `${dest.width}px`,
    })
    const animation = ghost.animate([
      { transform: entering && leaving ? `translate(${from.left - to.left}px, ${from.top - to.top}px)` : entering ? 'translateY(8px)' : 'none', opacity: entering ? .7 : .96 },
      { transform: entering ? 'translate(0, 0)' : 'translateY(-8px)', opacity: entering ? 1 : 0 },
    ], { duration: UI_MOTION_DURATION.standard * 1000, easing: UI_EASE_OUT_CSS })
    board.append(ghost)
    node.style.opacity = '0'
    const cleanup = () => {
      ghost.remove()
      node.style.removeProperty('opacity')
      this.flight = undefined
      board.removeEventListener('scroll', cleanup, true)
      node.removeEventListener('focusin', cleanup)
      document.removeEventListener('visibilitychange', cleanup)
      animation.onfinish = animation.oncancel = null
      animation.cancel()
    }
    this.flight = { id, cancel: cleanup }
    board.addEventListener('scroll', cleanup, true)
    node.addEventListener('focusin', cleanup)
    document.addEventListener('visibilitychange', cleanup)
    animation.onfinish = animation.oncancel = cleanup
  }

  componentWillUnmount() { this.flight?.cancel() }

  render() {
    return <>
      <span className="board-live" ref={this.live} role="status" aria-atomic="true" />
      {this.props.children}
    </>
  }
}
